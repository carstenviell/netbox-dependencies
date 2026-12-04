import gettext
import os
import re
from types import SimpleNamespace as NS

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import ProtectedError
from django.test import SimpleTestCase, TestCase

from circuits.models import Circuit, CircuitTermination, CircuitType, Provider, ProviderNetwork
from core.models import ObjectChange
from dcim.models import (Cable, Device, DeviceRole, DeviceType, Interface, Manufacturer, PowerFeed, PowerOutlet,
                         PowerPanel, PowerPort, Site, VirtualChassis)
from extras.models import Tag
from users.models import User
from utilities.exceptions import AbortRequest
from vpn.models import Tunnel, TunnelTermination

from .engine import (DEGRADED, OUTAGE, build_tree, compute_impact, find_cycles, invert, network_single_points,
                     power_single_points)
from .graph import endpoints
from .models import (Application, BusinessProcess, Dependency, DependencySettings, RedundancyGroup,
                     RedundancyGroupMember)


def base():
    hosts = ['host-a', 'host-b', 'host-c']
    return dict(
        names={}, feed_panel={'feed1': 'UV1', 'feed2': 'UV2'},
        device_power={'host-a': [['feed1'], ['feed2']], 'host-b': [['feed1'], ['feed2']],
                      'host-c': [['feed1'], ['feed2']], 'sw1': [['feed1']], 'sw2': [['feed2']]},
        device_links={'host-a': ['sw1', 'sw2'], 'host-b': ['sw1', 'sw2'], 'host-c': ['sw1', 'sw2'],
                      'sw1': hosts, 'sw2': hosts},
        cluster_hosts={'cl': hosts},
        vms=[('vm-erp', 'cl', None, False), ('vm-proxy-a', 'cl', 'host-a', True), ('vm-db', 'cl', None, False)],
        groups=[('grp-core', ['sw1', 'sw2'], 1)],
        edges=[('app-erp', 'vm-erp', 'hard'), ('app-erp', 'vm-db', 'hard'), ('app-erp', 'grp-core', 'hard'),
               ('proc', 'app-erp', 'hard'), ('app-backup', 'vm-proxy-a', 'degraded')],
    )


def run(seeds, scenario='outage', **over):
    d = base()
    d.update(over)
    return compute_impact(seeds, scenario=scenario, **d)


class EngineScenarios(SimpleTestCase):
    """The 15 scenarios of the former tests/test_engine.py (v1.0.6), unchanged in substance."""

    def test_01_one_switch(self):
        z, _g, _m = run(['sw1'])
        self.assertEqual((z.get('grp-core'), z.get('app-erp'), z.get('proc')), (DEGRADED,) * 3)
        self.assertNotIn('host-a', z)

    def test_02_both_switches(self):
        z, _g, _m = run(['sw1', 'sw2'])
        self.assertEqual((z['host-a'], z['cl'], z['proc']), (OUTAGE,) * 3)

    def test_03_host_outage(self):
        z, _g, m = run(['host-a'])
        self.assertNotIn('vm-erp', z)
        self.assertEqual((z['vm-proxy-a'], z['app-backup']), (OUTAGE, DEGRADED))
        self.assertNotIn('proc', z)
        self.assertNotIn('cl', z)
        self.assertEqual(len(m), 1)
        self.assertIn('restarted', m[0])
        self.assertIn('Up to 2', m[0])

    def test_04_host_maintenance(self):
        z, _g, m = run(['host-a'], 'maintenance')
        self.assertNotIn('vm-erp', z)
        self.assertEqual(z['vm-proxy-a'], OUTAGE)
        self.assertEqual(len(m), 1)
        self.assertIn('live migration', m[0])

    def test_05_quorum_lost(self):
        z, _g, _m = run(['host-a', 'host-b'])
        self.assertEqual((z['cl'], z['vm-db'], z['proc']), (OUTAGE,) * 3)

    def test_06_one_panel(self):
        z, _g, _m = run(['UV1'])
        self.assertEqual((z['feed1'], z['sw1'], z['grp-core']), (OUTAGE, OUTAGE, DEGRADED))
        self.assertNotIn('host-a', z)

    def test_07_both_panels(self):
        z, _g, _m = run(['UV1', 'UV2'])
        self.assertEqual((z['cl'], z['proc']), (OUTAGE, OUTAGE))

    def test_08_cycle(self):
        e = base()['edges'] + [('p1', 'p2', 'hard'), ('p2', 'p1', 'hard'), ('p1', 'app-erp', 'hard')]
        z, _g, _m = run(['sw1', 'sw2'], edges=e)
        self.assertEqual((z['p1'], z['p2']), (OUTAGE, OUTAGE))
        self.assertTrue(any(set(c) == {'p1', 'p2'} for c in find_cycles(e)))

    def test_09_none_edge(self):
        z, _g, _m = run(['host-a'], edges=[('x', 'vm-proxy-a', 'none')])
        self.assertNotIn('x', z)

    def test_10_qdevice(self):
        two = {'cl': ['host-a', 'host-b']}
        z, _g, _m = run(['host-a'], cluster_hosts=two)
        self.assertEqual(z['cl'], OUTAGE)
        d = base()
        d.update(cluster_hosts=two)
        z, _g, m = compute_impact(['host-a'], scenario='outage', qdevice_votes=1, **d)
        self.assertNotIn('cl', z)
        self.assertNotIn('vm-erp', z)
        self.assertEqual(len(m), 1)

    def test_11_cluster_gone_no_hints(self):
        z, _g, m = run(['host-a', 'host-b'])
        self.assertEqual(m, [])
        self.assertEqual(z['vm-erp'], OUTAGE)

    def test_12_tree(self):
        up = {'esx2': [('grp', 'requires [hard]')], 'esx1': [('grp', 'requires [hard]')],
              'grp': [('sw1', 'member'), ('sw2', 'member')], 'a': [('b', 'x')], 'b': [('a', 'x')]}
        self.assertEqual([(t, k) for t, k, _l, _h in build_tree('esx2', up)], [(1, 'grp'), (2, 'sw1'), (2, 'sw2')])
        self.assertEqual([(t, k) for t, k, _l, _h in build_tree('sw1', invert(up))],
                         [(1, 'grp'), (2, 'esx2'), (2, 'esx1')])
        self.assertEqual(build_tree('a', up)[-1][3], 'cycle')
        self.assertEqual(build_tree('esx2', up, max_depth=1), [(1, 'grp', 'requires [hard]', 'truncated')])

    def test_13_collapsed(self):
        up = {'vm%d' % i: [('cl', 'runs in cluster')] for i in range(5)}
        up['vmx'] = [('cl', 'runs in cluster')]
        up['app'] = [('vmx', 'runs on [hard]')]
        up['cl'] = [('host', 'host')]
        z = build_tree('host', invert(up))
        self.assertEqual([z[0][1], z[1][1], z[2][1]], ['cl', 'vmx', 'app'])
        self.assertEqual((z[3][3], len(z[3][1]), len(z)), ('collapsed', 5, 4))

    def test_14_group_as_source(self):
        d = base()
        d.update(groups=[('grp-core', ['c1', 'c2'], 1), ('grp-dist', ['d1', 'd2'], 1)],
                 edges=[('grp-dist', 'grp-core', 'hard'), ('host', 'grp-dist', 'hard')],
                 cluster_hosts={}, vms=[], device_links={}, device_power={})
        z, _g, _m = compute_impact(['c1', 'c2'], **d)
        self.assertEqual((z['grp-core'], z['grp-dist'], z['host']), (OUTAGE,) * 3)
        z, _g, _m = compute_impact(['c1'], **d)
        self.assertEqual((z['grp-dist'], z['host']), (DEGRADED, DEGRADED))

    def test_15_endpoints(self):
        ct, pp = NS(circuit='inet'), NS(device='patchpanel')
        self.assertEqual(endpoints(NS(connected_endpoints=[NS(device='sw1')], _path=None))[0].device, 'sw1')
        self.assertEqual(endpoints(NS(connected_endpoints=[], _path=NS(path_objects=[['itf'], ['cable'], [ct]]))), [ct])
        self.assertEqual(endpoints(NS(connected_endpoints=[], _path=NS(path_objects=[['itf'], ['cable'], [pp]]))), [])
        self.assertEqual(endpoints(NS(connected_endpoints=None, _path=None)), [])
        self.assertEqual(endpoints(NS(connected_endpoints=[], _path=NS(path_objects=[]))), [])


def campus(**over):
    """Two core and two distribution switches (both pairs interconnected), an access switch, a dual-homed host."""
    pairs = [('c1', 'c2'), ('d1', 'd2'), ('c1', 'd1'), ('c1', 'd2'), ('c2', 'd1'), ('c2', 'd2'),
             ('d1', 'acc'), ('d2', 'acc'), ('d1', 'host'), ('d2', 'host'), ('acc', 'pc')]
    links = {}
    for a, b in pairs + over.pop('extra', []):
        links.setdefault(a, set()).add(b)
        links.setdefault(b, set()).add(a)
    return dict(dict(names={}, feed_panel={}, device_power={}, device_links={k: sorted(v) for k, v in links.items()},
                     cluster_hosts={'cl': ['host']}, vms=[('vm', 'cl', None, False)], groups=[], edges=[],
                     core={'c1', 'c2'}, transit={'d1', 'd2', 'acc'}, net_links=links, report_partial=True), **over)


class DerivedScenarios(SimpleTestCase):
    """Network and power dependencies derived from the documentation - no groups, no edges."""

    def state(self, seeds, **over):
        return compute_impact(seeds, **campus(**over))[0]

    def test_both_cores(self):
        z = self.state(['c1', 'c2'])
        self.assertEqual({k for k, v in z.items() if v == OUTAGE}, {'c1', 'c2', 'd1', 'd2', 'acc', 'host', 'pc', 'cl', 'vm'})

    def test_without_core_roles_as_before(self):
        self.assertEqual(self.state(['c1', 'c2'], core=(), transit=()), {'c1': OUTAGE, 'c2': OUTAGE})

    def test_one_core(self):
        self.assertEqual(self.state(['c1']), {'c1': OUTAGE, 'd1': DEGRADED, 'd2': DEGRADED})
        self.assertEqual(self.state(['c1'], report_partial=False), {'c1': OUTAGE})

    def test_one_distribution_switch_does_not_degrade_the_core(self):
        self.assertEqual(self.state(['d1']), {'d1': OUTAGE, 'acc': DEGRADED, 'host': DEGRADED})

    def test_both_distribution_switches(self):
        z = self.state(['d1', 'd2'])
        self.assertEqual((z['host'], z['acc'], z['pc'], z['vm']), (OUTAGE,) * 4)
        self.assertNotIn('c1', z)

    def test_server_is_no_detour(self):
        # the host is also cabled to the access switch: traffic must not pass through it
        z = self.state(['d1', 'd2'], extra=[('host', 'other'), ('other', 'c1')])
        self.assertEqual((z['acc'], z['host']), (OUTAGE, OUTAGE))
        self.assertNotIn('other', z)

    def test_network_single_points(self):
        g = campus()
        self.assertEqual(network_single_points(g['core'], g['transit'], g['net_links']), {'acc': {'pc'}})
        self.assertEqual(network_single_points({'c1'}, {'c2', 'd1', 'd2', 'acc'}, g['net_links'])['c1'],
                         {'c2', 'd1', 'd2', 'acc', 'host', 'pc'})

    def test_tunnels(self):
        # c1 - vpn == tunnel == branch - bsw - bpc
        links = [('c1', 'vpn'), ('c2', 'vpn'), ('vpn', 'branch'), ('branch', 'bsw'), ('bsw', 'bpc')]
        g = dict(extra=links, transit={'d1', 'd2', 'acc', 'vpn', 'branch', 'bsw'})
        one = {('vpn', 'branch'): [({'inet1', 'inet2'}, {'dsl'})]}
        behind = {'branch', 'bsw', 'bpc'}

        def out(seeds, tunnels, **over):
            return {k for k, v in self.state(seeds, tunnels=tunnels, **g, **over).items() if v == OUTAGE} - set(seeds)
        self.assertEqual(out(['vpn'], one), behind)
        self.assertEqual(out(['branch'], one), behind - {'branch'})
        self.assertEqual(out(['dsl'], one), behind)
        self.assertEqual(out(['inet1'], one), set())
        self.assertEqual(out(['inet1', 'inet2'], one), behind)
        self.assertEqual(out(['dsl'], {('vpn', 'branch'): [(set(), set())]}), set())  # circuits not documented
        # a parallel tunnel with another circuit keeps the link
        self.assertEqual(out(['dsl'], {('vpn', 'branch'): [(set(), {'dsl'}), (set(), {'lte'})]}), set())
        points = network_single_points({'c1', 'c2'}, g['transit'], campus(extra=list(links))['net_links'], one)
        self.assertEqual((points['dsl'], points['vpn']), (behind, behind))
        self.assertNotIn('inet1', points)
        # second tunnel to another gateway: degraded only
        g['extra'] = links + [('c1', 'vpn2'), ('vpn2', 'branch')]
        g['transit'] = g['transit'] | {'vpn2'}
        z = self.state(['inet1', 'inet2'], tunnels=one, **g)
        self.assertEqual((z['branch'], z.get('bsw')), (DEGRADED, None))

    def test_partial_power(self):
        power = {'srv': [['pduA'], ['pduB']], 'pduA': [['f1']], 'pduB': [['f2']]}
        z = self.state(['pduA'], device_power=power)
        self.assertEqual(z['srv'], DEGRADED)
        self.assertNotIn('srv', self.state(['pduA'], device_power=power, report_partial=False))
        self.assertEqual(self.state(['pduA', 'pduB'], device_power=power)['srv'], OUTAGE)

    def test_power_single_points(self):
        pdus = {'pduA': [['f1']], 'pduB': [['f2']]}
        srv = {'srv': [['pduA'], ['pduB']]}
        self.assertEqual(power_single_points({'srv': [['pduA'], ['pduA']]}, {}), {'pduA': {'srv'}})
        separate = power_single_points({**srv, **pdus}, {'f1': 'P1', 'f2': 'P2'})
        self.assertFalse(any('srv' in d for d in separate.values()))
        same_panel = power_single_points({**srv, **pdus}, {'f1': 'P1', 'f2': 'P1'})
        self.assertEqual([k for k, d in same_panel.items() if 'srv' in d], ['P1'])
        # documentation loop: terminates
        self.assertEqual(power_single_points({'a': [['b']], 'b': [['a']]}, {}), {'a': {'b'}, 'b': {'a'}})


def grant(user, model, actions, constraints=None):
    """NetBox evaluates permissions via ObjectPermission only (Django user_permissions are ignored)."""
    from django.contrib.contenttypes.models import ContentType
    from users.models import ObjectPermission
    perm = ObjectPermission.objects.create(name=f'test {model.__name__} {actions}', actions=actions,
                                           constraints=constraints)
    perm.object_types.add(ContentType.objects.get_for_model(model))
    perm.users.add(user)


class ModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        site = Site.objects.create(name='S', slug='s')
        dt = DeviceType.objects.create(manufacturer=Manufacturer.objects.create(name='M', slug='m'), model='T', slug='t')
        role = DeviceRole.objects.create(name='R', slug='r')
        cls.sw1 = Device.objects.create(name='sw1', site=site, device_type=dt, role=role)
        cls.sw2 = Device.objects.create(name='sw2', site=site, device_type=dt, role=role)
        cls.secret = Device.objects.create(name='secret-host', site=site, device_type=dt, role=role)
        cls.app = Application.objects.create(name='ERP')
        cls.proc = BusinessProcess.objects.create(name='Billing', rto_hours=4, mtpd_hours=24, nis2_relevant=True)
        cls.grp = RedundancyGroup.objects.create(name='Core', min_active=1)
        ct = ContentType.objects.get_for_model(Device)
        for sw in (cls.sw1, cls.sw2):
            RedundancyGroupMember.objects.create(group=cls.grp, member_type=ct, member_id=sw.pk)

        def dep(src, tgt, crit='hard', type_='requires'):
            return Dependency.objects.create(source_type=ContentType.objects.get_for_model(src), source_id=src.pk,
                                             target_type=ContentType.objects.get_for_model(tgt), target_id=tgt.pk,
                                             type=type_, criticality=crit)
        dep(cls.proc, cls.app)
        dep(cls.app, cls.grp)
        dep(cls.app, cls.secret)

    def test_rto_mtpd_and_unique_name(self):
        with self.assertRaises(ValidationError):
            BusinessProcess(name='X', rto_hours=48, mtpd_hours=24).full_clean()
        with self.assertRaises(ValidationError):
            Application(name='erp').full_clean()  # case-insensitive unique

    def test_deletion_protection_and_member_cleanup(self):
        with self.assertRaises(AbortRequest), transaction.atomic():  # as NetBox views/API do
            self.secret.delete()
        self.assertTrue(Device.objects.filter(pk=self.secret.pk).exists())
        Dependency.objects.filter(target_id=self.secret.pk).delete()
        self.secret.delete()
        self.sw2.delete()  # member only -> allowed, membership removed
        self.assertEqual(self.grp.members.count(), 1)

    def test_views_and_analysis(self):
        admin = User.objects.create(username='admin_d', is_superuser=True)
        self.client.force_login(admin)
        for url in ('/plugins/dependencies/business-processes/', f'/plugins/dependencies/business-processes/{self.proc.pk}/',
                    '/plugins/dependencies/applications/', '/plugins/dependencies/redundancy-groups/',
                    f'/plugins/dependencies/redundancy-groups/{self.grp.pk}/', '/plugins/dependencies/dependencies/',
                    '/plugins/dependencies/dependencies/add/', '/plugins/dependencies/impact/',
                    f'/plugins/dependencies/tree/dcim/device/{self.sw1.pk}/', self.sw1.get_absolute_url(),
                    '/api/plugins/dependencies/dependencies/'):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        r = self.client.get(f'/plugins/dependencies/impact/?scenario=outage&device={self.sw1.pk}&device={self.sw2.pk}')
        self.assertContains(r, 'Billing')  # group outage -> app -> process
        self.assertContains(r, 'ERP')
        r = self.client.get(f'/plugins/dependencies/impact/?scenario=outage&device={self.sw1.pk}&export=csv')
        self.assertEqual(r['Content-Type'], 'text/csv; charset=utf-8')
        self.assertEqual(self.client.get('/plugins/dependencies/tree/auth/user/1/').status_code, 404)

    def test_object_pages_render_for_every_model(self):
        self.client.force_login(User.objects.create(username='admin_pages', is_superuser=True))
        for model in (BusinessProcess, Application, RedundancyGroup, RedundancyGroupMember, Dependency):
            url = model.objects.first().get_absolute_url()
            for page in ('', 'edit/', 'delete/', 'changelog/', 'journal/'):
                with self.subTest(model=model.__name__, page=page):
                    self.assertEqual(self.client.get(url + page).status_code, 200)

    def test_create_dependency_in_ui(self):
        self.client.force_login(User.objects.create(username='admin_create', is_superuser=True))
        ct = ContentType.objects.get_for_model(Device).pk
        add = '/plugins/dependencies/dependencies/add/'
        data = {'source_content_type': ct, 'source_object_id': self.sw1.pk, 'target_content_type': ct,
                'target_object_id': self.sw2.pk, 'type': 'requires', 'criticality': 'hard'}
        for button, type_ in (('_create', 'requires'), ('_addanother', 'runs_on')):
            with self.subTest(button=button):
                r = self.client.post(add, {**data, 'type': type_, button: '1'}, follow=True)
                self.assertEqual(r.status_code, 200)
                dep = Dependency.objects.get(source_id=self.sw1.pk, target_id=self.sw2.pk, type=type_)
                page = self.client.get(dep.get_absolute_url())
                self.assertContains(page, 'sw1')
                self.assertContains(page, 'sw2')

    def test_hidden_objects_not_disclosed(self):
        user = User.objects.create(username='limited')
        grant(user, Dependency, ['view'])
        grant(user, Device, ['view'], {'name__startswith': 'sw'})
        self.client.force_login(user)
        # secret-host is a target of ERP; with sw1+sw2 gone, nothing of it may leak
        r = self.client.get(f'/plugins/dependencies/impact/?scenario=outage&device={self.sw1.pk}&device={self.sw2.pk}')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'secret-host')
        self.assertNotContains(r, 'Billing')  # no permission on business processes
        r = self.client.get(f'/plugins/dependencies/tree/netbox_dependencies/application/{self.app.pk}/')
        self.assertEqual(r.status_code, 404)  # no view permission on the start object
        grant(user, Application, ['view'])
        r = self.client.get(f'/plugins/dependencies/tree/netbox_dependencies/application/{self.app.pk}/')
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, 'secret-host')  # hidden target of ERP
        self.assertContains(r, 'object not visible')

    def test_reasons_mask_hidden_objects(self):
        # ERP is visible, but the redundancy group that caused its outage is not: its name must not leak
        user = User.objects.create(username='reason_user')
        for model in (Dependency, Application, BusinessProcess):
            grant(user, model, ['view'])
        grant(user, Device, ['view'], {'name__startswith': 'sw'})
        self.client.force_login(user)
        url = f'/plugins/dependencies/impact/?scenario=outage&device={self.sw1.pk}&device={self.sw2.pk}'
        for r in (self.client.get(url), self.client.get(url + '&export=csv')):
            self.assertContains(r, 'ERP')
            self.assertNotContains(r, 'Core')
            self.assertContains(r, '(hidden object)')

    def test_panel_hides_invisible_peer(self):
        user = User.objects.create(username='panel_user')
        grant(user, Dependency, ['view'])
        grant(user, RedundancyGroup, ['view'])
        self.client.force_login(user)
        grp_page = self.client.get(self.grp.get_absolute_url())
        self.assertEqual(grp_page.status_code, 200)
        # a device page as seen by a user who can view the device but not the application that requires it
        grant(user, Device, ['view'])
        r = self.client.get(self.secret.get_absolute_url())
        self.assertNotContains(r, '>ERP<')
        self.assertContains(r, 'not shown')

    def test_dependencies_tab(self):
        user = User.objects.create(username='tab_user')
        grant(user, Device, ['view'])
        self.client.force_login(user)
        url = f'{self.secret.get_absolute_url()}dependencies/'
        self.assertEqual(self.client.get(url).status_code, 403)  # dependency permission required
        self.assertNotContains(self.client.get(self.secret.get_absolute_url()), url)  # no tab, no card
        grant(user, Dependency, ['view'])
        self.assertContains(self.client.get(self.secret.get_absolute_url()), url)
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, '>ERP<')
        self.assertContains(r, 'not shown')

    def test_csv_injection_neutralised(self):
        from .views import csv_safe
        self.assertEqual(csv_safe('=HYPERLINK("x")'), "'=HYPERLINK(\"x\")")
        self.assertEqual(csv_safe('normal'), 'normal')

    def test_api_create_dependency_validates_objects(self):
        admin = User.objects.create(username='admin_api', is_superuser=True)
        self.client.force_login(admin)
        r = self.client.post('/api/plugins/dependencies/dependencies/', {
            'source_type': 'dcim.device', 'source_id': 999999, 'target_type': 'dcim.device',
            'target_id': self.sw1.pk, 'type': 'requires'}, content_type='application/json')
        self.assertEqual(r.status_code, 400)
        # a user who cannot view sw1 gets the same answer as for a non-existing object
        user = User.objects.create(username='api_limited')
        grant(user, Dependency, ['add', 'view'])
        grant(user, Device, ['view'], {'name': 'sw2'})
        self.client.force_login(user)
        r = self.client.post('/api/plugins/dependencies/dependencies/', {
            'source_type': 'dcim.device', 'source_id': self.sw2.pk, 'target_type': 'dcim.device',
            'target_id': self.sw1.pk, 'type': 'requires'}, content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertIn('target_id', r.json())


class DerivedViewTests(TestCase):
    """Real cables, stacks and power in the database."""
    @classmethod
    def setUpTestData(cls):
        cls.site = Site.objects.create(name='S', slug='s')
        dt = DeviceType.objects.create(manufacturer=Manufacturer.objects.create(name='M', slug='m'), model='T', slug='t')
        cls.roles = {r: DeviceRole.objects.create(name=r, slug=r) for r in ('core', 'dist', 'server', 'pdu')}

        def dev(name, role, **kw):
            return Device.objects.create(name=name, site=cls.site, device_type=dt, role=cls.roles[role], **kw)
        cls.vc = VirtualChassis.objects.create(name='STACK-D')
        cls.core1 = dev('core1', 'core')
        cls.core2 = dev('core2', 'core')
        # stack without documented stacking cable, each member has one uplink
        cls.dist1 = dev('dist1', 'dist', virtual_chassis=cls.vc, vc_position=1)
        cls.dist2 = dev('dist2', 'dist', virtual_chassis=cls.vc, vc_position=2)
        cls.server = dev('server1', 'server')
        cls.pdu = dev('pdu1', 'pdu')
        cls.lonely = dev('lonely-switch', 'dist')
        cls.n = 0
        for a, b, mgmt in ((cls.core1, cls.dist1, False), (cls.core2, cls.dist2, False), (cls.dist1, cls.server, False),
                           (cls.server, cls.core1, True)):  # management port, no data path
            cls.n += 1
            ends = [Interface.objects.create(device=d, name=f'p{cls.n}', type='1000base-t', mgmt_only=mgmt and d == cls.server)
                    for d in (a, b)]
            Cable(a_terminations=[ends[0]], b_terminations=[ends[1]]).save()
        panel = PowerPanel.objects.create(site=cls.site, name='UV1')
        feed = PowerFeed.objects.create(power_panel=panel, name='F1')
        Cable(a_terminations=[PowerPort.objects.create(device=cls.pdu, name='in')], b_terminations=[feed]).save()
        for i in (1, 2):
            Cable(a_terminations=[PowerPort.objects.create(device=cls.server, name=f'PSU{i}')],
                  b_terminations=[PowerOutlet.objects.create(device=cls.pdu, name=f'o{i}')]).save()
        PowerPort.objects.create(device=cls.core1, name='PSU1')  # documented, but not cabled
        cls.admin = User.objects.create(username='admin_derived', is_superuser=True)

    def configure(self, **fields):
        s = DependencySettings.load()
        for k, v in fields.items():
            setattr(s, k, v)
        s.save()
        s.core_roles.set([self.roles['core']])
        s.transit_roles.set([self.roles['dist']])
        return s

    def impact(self, *devices, scenario='outage'):
        r = self.client.get('/plugins/dependencies/impact/', {'scenario': scenario, 'device': [d.pk for d in devices]})
        self.assertEqual(r.status_code, 200)
        return r, {row['obj']: (row['level'], str(row['reason'])) for row in r.context['others']}

    def test_settings_page(self):
        url = '/plugins/dependencies/settings/'
        user = User.objects.create(username='no_admin')
        grant(user, DependencySettings, ['view', 'change'])
        self.client.force_login(user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).status_code, 200)
        tag = Tag.objects.create(name='Boundary', slug='boundary')
        r = self.client.post(url, {'core_roles': [self.roles['core'].pk], 'transit_roles': [self.roles['dist'].pk],
                                   'access_links': 'any', 'boundary_tag': tag.pk,
                                   'stack_maintenance': 'stack', 'stack_exceptions': [self.vc.pk],
                                   'qdevice_votes': 1, 'no_ha_tag': 'no-ha'}, follow=True)
        self.assertContains(r, 'Settings saved.')
        s = DependencySettings.load()
        self.assertEqual((list(s.core_roles.all()), s.stack_maintenance, s.report_partial, s.qdevice_votes),
                         ([self.roles['core']], 'stack', False, 1))
        change = ObjectChange.objects.filter(changed_object_type=ContentType.objects.get_for_model(s),
                                             action='update').latest('time')
        self.assertEqual(change.postchange_data['stack_maintenance'], 'stack')
        self.assertEqual((change.prechange_data['access_links'], change.postchange_data['access_links']), ('both', 'any'))
        self.assertEqual(change.postchange_data['core_roles'], [self.roles['core'].pk])
        self.assertEqual((change.prechange_data['boundary_tag'], change.postchange_data['boundary_tag']), (None, tag.pk))
        with self.assertRaises(ProtectedError), transaction.atomic():  # would silently change every analysis
            tag.delete()
        # settings are the default of the impact analysis, an explicit value wins
        page = self.client.get('/plugins/dependencies/impact/', {'scenario': 'outage', 'device': self.core1.pk})
        self.assertEqual(page.context['form'].cleaned_data['qdevice_votes'], 1)
        page = self.client.get('/plugins/dependencies/impact/', {'scenario': 'outage', 'device': self.core1.pk,
                                                                 'qdevice_votes': 0})
        self.assertEqual(page.context['form'].cleaned_data['qdevice_votes'], 0)

    def test_settings_serializer_for_event_rules(self):
        from extras.events import serialize_for_event
        tag = Tag.objects.create(name='Boundary', slug='boundary')
        data = serialize_for_event(self.configure(boundary_tag=tag))
        self.assertEqual((data['stack_maintenance'], data['boundary_tag']), ('member', tag.pk))

    def test_impact_follows_cabling(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get('/plugins/dependencies/impact/'), 'No core roles are set')
        self.configure()
        r, z = self.impact(self.core1)
        self.assertNotContains(r, 'No core roles are set')
        self.assertEqual(z[self.dist1][0], DEGRADED)  # reaches core2 through the stack
        self.assertNotIn(self.server, z)
        self.assertContains(r, 'without a documented path')  # lonely-switch
        _r, z = self.impact(self.core1, self.core2)
        self.assertEqual((z[self.dist1][0], z[self.server][0]), (OUTAGE, OUTAGE))
        _r, z = self.impact(self.dist1)
        self.assertEqual(z[self.server][0], OUTAGE)  # the management port is no data path

    def access_link(self, a, b, modes=('access', 'access'), lag=False):
        self.n += 1
        ends = []
        for d, mode in zip((a, b), modes):
            parent = Interface.objects.create(device=d, name=f'lag{self.n}', type='lag', mode=mode) if lag else None
            ends.append(Interface.objects.create(device=d, name=f'x{self.n}', type='1000base-t', lag=parent,
                                                 mode='' if lag else mode))
        Cable(a_terminations=[ends[0]], b_terminations=[ends[1]]).save()
        return ends

    def foreign_network(self):
        """Second network with its own core: core-b - dist-b - server-b"""
        dt = self.core1.device_type
        core, dist, server = (Device.objects.create(name=n, site=self.site, device_type=dt, role=self.roles[r])
                              for n, r in (('core-b', 'core'), ('dist-b', 'dist'), ('server-b', 'server')))
        self.access_link(core, dist, ('tagged', 'tagged'))
        self.access_link(dist, server, ('access', 'access'))  # a server on an access port is no boundary
        return core, dist, server

    def test_access_ports_between_switches_are_a_boundary(self):
        self.client.force_login(self.admin)
        self.configure()
        core, dist, server = self.foreign_network()
        self.access_link(self.dist1, dist)
        # the foreign core is no alternative path, the foreign network is not affected
        z = self.impact(self.core1, self.core2)[1]
        self.assertEqual((z[self.dist1][0], z[self.server][0]), (OUTAGE, OUTAGE))
        self.assertFalse({core, dist, server} & set(z))
        z = self.impact(core)[1]
        self.assertEqual({o: lvl for o, (lvl, _r) in z.items() if o != core}, {dist: OUTAGE, server: OUTAGE})
        # 2.2.0 behaviour
        self.configure(access_links='follow')
        self.assertNotIn(self.server, self.impact(self.core1, self.core2)[1])

    def test_access_port_on_one_end(self):
        self.client.force_login(self.admin)
        _core, dist, _server = self.foreign_network()
        self.access_link(self.dist1, dist, ('access', ''))
        self.configure()
        self.assertNotIn(self.server, self.impact(self.core1, self.core2)[1])
        self.configure(access_links='any')
        z = self.impact(self.core1, self.core2)[1]
        self.assertEqual(z[self.server][0], OUTAGE)
        self.assertNotIn(dist, z)

    def test_access_lag_and_parallel_trunk(self):
        self.client.force_login(self.admin)
        self.configure()
        _core, dist, _server = self.foreign_network()
        self.access_link(self.dist1, dist, lag=True)
        self.assertEqual(self.impact(self.core1, self.core2)[1][self.server][0], OUTAGE)
        tab = f'{self.dist1.get_absolute_url()}dependencies/'
        self.assertContains(self.client.get(tab), 'Not followed (network boundary)')
        self.access_link(self.dist1, dist, ('tagged', 'tagged'))
        self.assertNotIn(self.server, self.impact(self.core1, self.core2)[1])
        self.assertNotContains(self.client.get(tab), 'Not followed (network boundary)')

    def test_access_boundary_is_visible_and_masked(self):
        self.client.force_login(self.admin)
        self.configure()
        self.access_link(self.dist1, self.lonely)
        self.assertNotIn(self.lonely, self.impact(self.dist1)[1])
        self.assertContains(self.client.get('/plugins/dependencies/redundancy/'), 'connected via network boundaries only')
        tab = f'{self.dist1.get_absolute_url()}dependencies/'
        self.assertContains(self.client.get(tab), 'lonely-switch')
        user = User.objects.create(username='limited_boundary')
        grant(user, Device, ['view'], {'name': 'dist1'})
        grant(user, Dependency, ['view'])
        self.client.force_login(user)
        r = self.client.get(tab)
        self.assertContains(r, 'Not followed (network boundary)')
        self.assertNotContains(r, 'lonely-switch')

    def branch(self, name, *hubs, role='dist', status='active', roles=('hub', 'spoke'), tunnel=None):
        """Branch router with a tunnel to each hub and a switch with a client behind it."""
        dt = self.core1.device_type
        router, switch, client = (Device.objects.create(name=f'{name}-{n}', site=self.site, device_type=dt, role=self.roles[r])
                                  for n, r in (('router', 'dist'), ('switch', role), ('client', 'server')))
        self.access_link(router, switch, ('tagged', 'tagged'))
        self.access_link(switch, client)
        for hub in hubs:
            t = tunnel or Tunnel.objects.create(name=f'{hub}-{name}', status=status, encapsulation='wireguard')
            for d, r in zip((hub, router), roles):
                if tunnel and r == 'hub' and t.terminations.filter(role='hub').exists():
                    continue
                wg = Interface.objects.create(device=d, name=f'wg-{t.pk}-{name}', type='virtual')
                TunnelTermination.objects.create(tunnel=t, termination=wg, role=r)
        return router, switch, client

    def circuit(self, device, cid, far_side=None):
        provider = Provider.objects.get_or_create(name='P', slug='p')[0]
        c = Circuit.objects.create(cid=cid, provider=provider, type=CircuitType.objects.get_or_create(name='I', slug='i')[0])
        a = CircuitTermination.objects.create(circuit=c, term_side='A', termination=self.site)
        if far_side == 'network':
            far_side = ProviderNetwork.objects.get_or_create(provider=provider, name='Internet')[0]
        if far_side:
            CircuitTermination.objects.create(circuit=c, term_side='Z', termination=far_side)
        wan = Interface.objects.create(device=device, name=f'wan-{cid}', type='1000base-t')
        Cable(a_terminations=[wan], b_terminations=[a]).save()
        return c

    def vpn_gateway(self, name='vpn-hq'):
        gw = Device.objects.create(name=name, site=self.site, device_type=self.core1.device_type, role=self.roles['dist'])
        self.access_link(gw, self.core1, ('tagged', 'tagged'))
        return gw

    def test_tunnel_connects_branch(self):
        self.client.force_login(self.admin)
        self.configure()
        vpn = self.vpn_gateway()
        router, switch, client = self.branch('b1', vpn)
        for scenario in ('outage', 'maintenance'):
            z = self.impact(vpn, scenario=scenario)[1]
            self.assertEqual([z[d][0] for d in (router, switch, client)], [OUTAGE] * 3)
            z = self.impact(router, scenario=scenario)[1]
            self.assertEqual({d: v[0] for d, v in z.items()}, {switch: OUTAGE, client: OUTAGE})
        self.assertContains(self.client.get(f'{router.get_absolute_url()}dependencies/'), 'vpn-hq')
        self.assertContains(self.client.get(f'/plugins/dependencies/tree/dcim/device/{router.pk}/'), 'uplink (tunnel)')
        Tunnel.objects.update(status='planned')
        self.assertNotIn(router, self.impact(vpn)[1])

    def test_tunnel_circuits(self):
        self.client.force_login(self.admin)
        self.configure()
        vpn = self.vpn_gateway()
        router, switch, _client = self.branch('b1', vpn)
        hq = [self.circuit(vpn, 'HQ-1'), self.circuit(vpn, 'HQ-2', far_side=self.site)]
        dsl = self.circuit(router, 'DSL', far_side='network')

        def affected(*circuits):
            r = self.client.get('/plugins/dependencies/impact/', {'scenario': 'outage', 'circuit': [c.pk for c in circuits]})
            return {row['obj'] for row in r.context['others'] if row['level'] == OUTAGE}
        self.assertLessEqual({router, switch}, affected(dsl))
        self.assertFalse(affected(hq[0]))
        self.assertFalse(affected(hq[1]))
        self.assertLessEqual({router, switch}, affected(*hq))
        r = self.client.get('/plugins/dependencies/redundancy/')
        causes = {c['obj']: c['devices'] for c in r.context['causes']}
        self.assertIn(switch, causes[dsl])
        self.assertNotIn(hq[0], causes)
        self.assertContains(self.client.get(f'/plugins/dependencies/tree/dcim/device/{router.pk}/'), 'DSL')

    def test_tunnel_hub_and_spoke(self):
        self.client.force_login(self.admin)
        self.configure()
        vpn = self.vpn_gateway()
        tunnel = Tunnel.objects.create(name='mesh', status='active', encapsulation='wireguard')
        r1 = self.branch('b1', vpn, tunnel=tunnel)[0]
        r2 = self.branch('b2', vpn, tunnel=tunnel)[0]
        self.access_link(r1, self.core2, ('tagged', 'tagged'))  # b1 has a second way to the core
        z = self.impact(vpn)[1]
        self.assertEqual(z[r2][0], OUTAGE)  # not via b1
        self.assertNotEqual(z.get(r1, (0,))[0], OUTAGE)
        TunnelTermination.objects.update(role='peer')
        self.assertNotEqual(self.impact(vpn)[1].get(r2, (0,))[0], OUTAGE)

    def test_tunnel_between_networks_with_own_core(self):
        self.client.force_login(self.admin)
        self.configure()
        vpn = self.vpn_gateway()
        self.access_link(vpn, self.dist1, ('tagged', 'tagged'))
        router, core_b, _client = self.branch('b1', vpn, role='core')
        z = self.impact(self.core1, self.core2)[1]
        self.assertEqual((z[self.dist1][0], z[vpn][0]), (OUTAGE, OUTAGE))  # core_b is no alternative path
        self.assertFalse({router, core_b} & set(z))

    def test_boundary_tag(self):
        """VPN router with a port in the DMZ and one at the core; its firewall blocks the traffic between them."""
        self.client.force_login(self.admin)
        tag = Tag.objects.create(name='Boundary', slug='boundary')
        vpn, firewall = self.vpn_gateway(), self.vpn_gateway('firewall')
        router = self.branch('b1', vpn)[0]
        dt = self.core1.device_type
        dmz, web, direct = (Device.objects.create(name=n, site=self.site, device_type=dt, role=self.roles[r])
                            for n, r in (('dmz-switch', 'dist'), ('dmz-web', 'server'), ('dmz-direct', 'server')))
        self.access_link(firewall, dmz, ('tagged', 'tagged'))
        self.access_link(dmz, web)
        self.access_link(vpn, direct, ('', ''))[0].tags.add(tag)  # an end device stays dependent on the router
        ports = self.access_link(vpn, dmz, ('', ''), lag=True)
        tab = f'{dmz.get_absolute_url()}dependencies/'

        def levels(device):
            z = self.impact(device)[1]
            return [z.get(d, (0,))[0] for d in (dmz, web, direct, router)]

        for setting in (None, tag):  # without tagged port or without the setting: the VPN router is a path to the core
            self.configure(boundary_tag=setting)
            self.assertEqual(levels(firewall), [DEGRADED, 0, 0, 0])
        self.assertNotContains(self.client.get(tab), 'Not followed')

        for access_links in ('both', 'follow'):
            self.configure(boundary_tag=tag, access_links=access_links)
            for port in (*ports, *(p.lag for p in ports)):  # either end, member or LAG
                with self.subTest(access_links=access_links, port=str(port), device=str(port.device)):
                    port.tags.add(tag)
                    self.assertEqual(levels(firewall), [OUTAGE, OUTAGE, 0, 0])
                    self.assertEqual(levels(vpn), [0, 0, OUTAGE, OUTAGE])
                    r = self.client.get(tab)
                    self.assertContains(r, 'Not followed (network boundary)')
                    self.assertContains(r, 'vpn-hq')
                    port.tags.remove(tag)

        ports[0].tags.add(tag)
        r = self.client.get('/plugins/dependencies/redundancy/')
        self.assertIn(dmz, {c['obj']: c['devices'] for c in r.context['causes']}[firewall])
        self.configure(boundary_tag=None)
        self.assertEqual(levels(firewall), [DEGRADED, 0, 0, 0])

    def test_stack_maintenance(self):
        self.client.force_login(self.admin)
        s = self.configure()
        self.assertNotIn(self.dist2, self.impact(self.dist1, scenario='maintenance')[1])
        s = self.configure(stack_maintenance='stack')
        z = self.impact(self.dist1, scenario='maintenance')[1]
        self.assertEqual(z[self.dist2], (OUTAGE, 'restarts together with stack STACK-D'))
        self.assertNotIn(self.dist2, self.impact(self.dist1)[1])  # unplanned outage: only the device itself
        s.stack_exceptions.add(self.vc)
        self.assertNotIn(self.dist2, self.impact(self.dist1, scenario='maintenance')[1])
        self.configure(stack_maintenance='member')  # exception now means: this stack restarts as a whole
        self.assertIn(self.dist2, self.impact(self.dist1, scenario='maintenance')[1])

    def test_redundancy_page(self):
        self.client.force_login(self.admin)
        self.configure()
        url = '/plugins/dependencies/redundancy/'
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual({(str(c['obj']), c['count']) for c in r.context['causes']},
                         {('UV1', 2), ('F1', 2), ('pdu1', 1), ('dist1', 1)})
        self.assertEqual({(str(p['obj']), p['kind']) for p in r.context['power']},
                         {('server1', 'common'), ('core1', 'undocumented'), ('core1', 'single')})
        self.assertContains(r, '2 power supplies, but a common source')
        self.assertContains(r, 'lonely-switch')
        self.assertContains(self.client.get(url + '?export=csv'), 'server1;')
        r = self.client.get(url, {'role': self.roles['core'].pk})
        self.assertEqual({str(p['obj']) for p in r.context['power']}, {'core1'})

    def test_device_tab_and_tree(self):
        self.client.force_login(self.admin)
        self.configure()
        r = self.client.get(f'{self.server.get_absolute_url()}dependencies/')
        for text in ('Derived from the documentation', 'dist1', 'pdu1', 'UV1', 'but a common source'):
            self.assertContains(r, text)
        r = self.client.get(f'/plugins/dependencies/tree/dcim/device/{self.server.pk}/')
        self.assertContains(r, 'uplink (cabling)')
        self.assertContains(r, 'core1')

    def test_hidden_objects_not_disclosed(self):
        self.configure(stack_maintenance='stack')
        user = User.objects.create(username='derived_limited')
        self.client.force_login(user)
        self.assertEqual(self.client.get('/plugins/dependencies/redundancy/').status_code, 403)
        grant(user, Dependency, ['view'])
        grant(user, Device, ['view'], {'name__in': ['server1', 'dist2']})
        pages = [self.client.get('/plugins/dependencies/redundancy/'),
                 self.client.get('/plugins/dependencies/redundancy/?export=csv'),
                 self.client.get(f'{self.server.get_absolute_url()}dependencies/'),
                 self.client.get(f'/plugins/dependencies/tree/dcim/device/{self.server.pk}/'),
                 self.client.get('/plugins/dependencies/impact/', {'scenario': 'maintenance', 'device': self.dist2.pk})]
        for r in pages:
            self.assertEqual(r.status_code, 200)
            for name in ('dist1', 'pdu1', 'UV1', 'core1', 'lonely-switch', 'STACK-D'):
                self.assertNotContains(r, name)
        self.assertContains(pages[0], 'server1')
        self.assertContains(pages[0], '(hidden object)')


class TranslationTests(TestCase):
    def test_compiled_catalog_is_current(self):
        """django.mo is shipped (target systems usually lack gettext) - it must contain every translated msgid."""
        base_dir = os.path.join(os.path.dirname(__file__), 'locale', 'de', 'LC_MESSAGES')
        po = open(os.path.join(base_dir, 'django.po'), encoding='utf-8').read()
        with open(os.path.join(base_dir, 'django.mo'), 'rb') as f:
            catalog = gettext.GNUTranslations(f)._catalog
        missing = [m for m in re.findall(r'^msgid "(.+)"\nmsgstr "(?!")', po, re.M)
                   if m.replace('\\"', '"') not in catalog]
        self.assertEqual(missing, [], 'django.mo is outdated - run makemessages/msgfmt (see CLAUDE.md)')
        self.assertEqual(re.findall(r'^#, .*fuzzy.*\n(?:#\|.*\n)*msgid "(.*)"', po, re.M), [], 'fuzzy (guessed) translations - fix them')

    def test_all_texts_are_translated(self):
        """Finds texts that makemessages misses (e.g. gettext_lazy imported under another name)."""
        base_dir = os.path.dirname(__file__)
        with open(os.path.join(base_dir, 'locale', 'de', 'LC_MESSAGES', 'django.mo'), 'rb') as f:
            catalog = gettext.GNUTranslations(f)._catalog
        missing = set()
        for name in os.listdir(base_dir):
            if name.endswith('.py') and name != 'tests.py':
                with open(os.path.join(base_dir, name), encoding='utf-8') as f:
                    texts = re.findall(r"\b(?:_\w?|gettext\w*)\('([^'\\]+)'\)", f.read())
                missing |= {t for t in texts if t not in catalog}
        self.assertEqual(missing, set())
