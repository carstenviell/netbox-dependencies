"""
Load the dependency graph from NetBox (core objects + plugin models) into the plain data
structures of engine.py. Ported from the former custom scripts; read-only.
"""
from collections import defaultdict
from itertools import chain, combinations

from django.contrib.contenttypes.models import ContentType
from django.db.models import Count
from django.utils.translation import gettext as _

from circuits.models import Circuit, CircuitTermination
from dcim.choices import InterfaceModeChoices
from dcim.models import Device, Interface, PowerFeed, PowerOutlet, PowerPanel, PowerPort
from dcim.utils import decompile_path_node
from virtualization.models import Cluster, VirtualMachine
from vpn.choices import TunnelStatusChoices, TunnelTerminationRoleChoices
from vpn.models import TunnelTermination

from .choices import AccessLinkChoices, DependencyTypeChoices
from .engine import network_depths, network_single_points, power_single_points, uplinks
from .models import Dependency, RedundancyGroup


def key(obj):
    return (obj._meta.label_lower, obj.pk) if obj is not None else None


def endpoints(itf):
    """
    Peers of a cabled interface. If the path ends in a circuit (typical for an internet uplink: no provider side
    documented, or only a provider network or site), there is no device at the far end. Then the last circuit
    termination of the path counts (also across patch panels).
    """
    eps = itf.connected_endpoints or []
    path = getattr(itf, '_path', None)
    if path is not None and not any(getattr(o, 'device', None) for o in eps):
        steps = ([o for o in step if getattr(o, 'circuit', None) is not None] for step in reversed(path.path_objects))
        eps = next((step for step in steps if step), eps)
    return eps


class Registry:
    """Collects objects by key and their display names."""

    def __init__(self):
        self.objs, self.names = {}, {}

    def __call__(self, obj):
        if obj is None:
            return None
        k = key(obj)
        if k not in self.objs:
            self.objs[k] = obj
            self.names[k] = str(obj)
        return k


def _path_ends(model, *fields):
    """
    (device_id, values of fields, [(model label, pk)] at the far end) for every cabled component of the model.
    Reads the stored cable paths in one query instead of connected_endpoints per component. Same rule as
    endpoints(): if the path does not end at a component, its last circuit termination counts.
    """
    labels = {ct.pk: f'{ct.app_label}.{ct.model}' for ct in ContentType.objects.filter(app_label__in=('dcim', 'circuits'))}
    rows = model.objects.filter(cable__isnull=False, _path__isnull=False).values_list(
        'device_id', '_path__path', '_path__is_complete', *fields)
    for device_id, path, complete, *values in rows.order_by('device_id', 'pk'):
        steps = ([(labels.get(ct), pk) for ct, pk in map(decompile_path_node, step)] for step in reversed(path))
        ends = next(steps, [])
        if not complete or any(label == 'circuits.providernetwork' for label, _pk in ends):
            circuits = ([e for e in step if e[0] == 'circuits.circuittermination'] for step in chain([ends], steps))
            ends = next((step for step in circuits if step), [])
        yield device_id, values, ends


class Infrastructure:
    """
    Cabling, stacks and power as documented in NetBox, as plain keys for engine.py.
      device_links  {dev: [peer per cabled interface]} - devices and circuits
      net_links     {dev: {peer dev}} - data paths: cables without management-only ports, virtual chassis, tunnels
      tunnels       {(dev, dev): [...]} - the part of net_links that only exists through tunnels, see engine.dead_tunnels
      boundaries    {dev: {peer dev}} - switches connected via network boundaries only (access ports, tag), neither in device_links nor net_links
      core, transit {dev}
      device_power  {dev: [[source, ...] per cabled power port]}
      feed_panel    {feed: panel}
    """

    def __init__(self, reg, settings):
        self.reg, self.settings = reg, settings
        self.devices = {d.pk: d for d in Device.objects.select_related('device_type__manufacturer', 'virtual_chassis')}
        self._load_network()
        self._load_power()

    def _dev(self, pk):
        return self.reg(self.devices.get(pk))

    def _load_network(self):
        reg, dev = self.reg, self._dev
        roles = {field: set(getattr(self.settings, field).values_list('pk', flat=True))
                 for field in ('core_roles', 'transit_roles')}
        self.core = {reg(d) for d in self.devices.values() if d.role_id in roles['core_roles']}
        self.transit = {reg(d) for d in self.devices.values() if d.role_id in roles['transit_roles']} - self.core

        forwarding = self.core | self.transit

        # e.g. a firewall blocks the traffic between this port and the others - not derivable from the documentation
        tag = self.settings.boundary_tag_id
        tagged = set(Interface.objects.filter(tags=tag).values_list('pk', flat=True)) if tag else set()

        def is_boundary(a, b, modes, ports):
            """
            Two forwarding devices with separate networks: a port (or its LAG) has the boundary tag, or they are
            connected via access ports and only pass a single VLAN on.
            """
            if a == b or a not in forwarding or b not in forwarding:
                return False
            if not tagged.isdisjoint(ports):
                return True
            access = [mode == InterfaceModeChoices.MODE_ACCESS for mode in modes]
            return {AccessLinkChoices.BOTH: all(access), AccessLinkChoices.ANY: any(access)}.get(
                self.settings.access_links, False)

        # the 802.1Q mode of a LAG member is documented on the LAG
        interfaces = {pk: (device_id, mgmt, lag_mode or mode, lag) for pk, device_id, mgmt, mode, lag_mode, lag in
                      Interface.objects.filter(cable__isnull=False).values_list(
                          'pk', 'device_id', 'mgmt_only', 'mode', 'lag__mode', 'lag_id')}
        circuits = {t.pk: t.circuit for t in CircuitTermination.objects.select_related('circuit__provider')}
        self.device_links, self.net_links, self.boundaries = defaultdict(list), defaultdict(set), defaultdict(set)
        dev_circuits = defaultdict(set)
        for device_id, (port, mgmt_only, mode, lag_mode, lag), ends in _path_ends(
                Interface, 'pk', 'mgmt_only', 'mode', 'lag__mode', 'lag_id'):
            a = dev(device_id)
            for label, pk in ends:
                if label == 'dcim.interface' and pk in interfaces:
                    peer_id, peer_mgmt, peer_mode, peer_lag = interfaces[pk]
                    b = dev(peer_id)
                    if is_boundary(a, b, (lag_mode or mode, peer_mode), (port, lag, pk, peer_lag)):
                        self.boundaries[a].add(b)
                        self.boundaries[b].add(a)
                        continue
                    self.device_links[a].append(b)
                    if not mgmt_only and not peer_mgmt and a != b:
                        self.net_links[a].add(b)
                        self.net_links[b].add(a)
                elif label == 'circuits.circuittermination' and circuits.get(pk) is not None:
                    self.device_links[a].append(reg(circuits[pk]))
                    dev_circuits[a].add(reg(circuits[pk]))

        # members of a virtual chassis are connected, even if the stacking cables are not documented
        stacks = defaultdict(list)
        for d in self.devices.values():
            if d.virtual_chassis_id:
                stacks[d.virtual_chassis_id].append(reg(d))
        for members in stacks.values():
            for m in members:
                self.net_links[m].update(x for x in members if x != m)
            shared = set().union(*(dev_circuits[m] for m in members))  # a stack uses the circuits of all members
            dev_circuits.update({m: shared for m in members})

        self._load_tunnels(dev_circuits)

        # a parallel trunk or a common stack connects the devices anyway
        for k, peers in self.boundaries.items():
            peers -= self.net_links.get(k, set())

    def _load_tunnels(self, dev_circuits):
        """Active tunnels between device interfaces are links like cables (hub and spoke: not between the spokes)."""
        ends = defaultdict(list)
        terminations = TunnelTermination.objects.filter(
            tunnel__status=TunnelStatusChoices.STATUS_ACTIVE,
            termination_type=ContentType.objects.get_for_model(Interface))
        devices = dict(Interface.objects.filter(pk__in=terminations.values('termination_id')).values_list('pk', 'device_id'))
        for tunnel, role, pk in terminations.values_list('tunnel_id', 'role', 'termination_id'):
            if pk in devices:
                ends[tunnel].append((self._dev(devices[pk]), role))

        cores = {}  # cores that are reachable without tunnels

        def own_cores(k):
            if k not in cores:
                cores[k] = self.core & set(network_depths({k}, self.core | self.transit, self.net_links))
            return cores[k]

        spoke = TunnelTerminationRoleChoices.ROLE_SPOKE
        self.tunnels = defaultdict(list)
        for terms in ends.values():
            for (a, role_a), (b, role_b) in combinations(sorted(terms), 2):
                if a == b or role_a == role_b == spoke or b in self.net_links.get(a, ()):
                    continue
                # two networks with a core of their own: the core of the other one is no alternative path
                if own_cores(a) and own_cores(b) and not own_cores(a) & own_cores(b):
                    continue
                self.tunnels[a, b].append((dev_circuits.get(a, set()), dev_circuits.get(b, set())))
        for a, b in self.tunnels:
            self.net_links[a].add(b)
            self.net_links[b].add(a)

    def _load_power(self):
        reg, dev = self.reg, self._dev
        feeds = {f.pk: f for f in PowerFeed.objects.select_related('power_panel')}
        self.feed_panel = {reg(f): reg(f.power_panel) for f in feeds.values()}
        outlets = dict(PowerOutlet.objects.values_list('pk', 'device_id'))
        self.device_power = defaultdict(list)
        for device_id, _values, ends in _path_ends(PowerPort):
            sources = []
            for label, pk in ends:
                if label == 'dcim.powerfeed' and pk in feeds:
                    sources.append(reg(feeds[pk]))
                elif label == 'dcim.poweroutlet' and pk in outlets:  # PDU, UPS
                    sources.append(dev(outlets[pk]))
            self.device_power[dev(device_id)].append(sources)

    def uplinks(self):
        return uplinks(self.core, self.transit, self.net_links,
                       network_depths(self.core, self.transit, self.net_links))

    def single_points(self):
        """{'power'|'network': {cause: {devices that fail if only the cause fails}}}"""
        return {'power': power_single_points(self.device_power, self.feed_panel),
                'network': network_single_points(self.core, self.transit, self.net_links, self.tunnels)}

    def power_findings(self, power_points):
        """Devices whose power supply is not (verifiably) redundant: [(dev, kind, text, [common sources])]"""
        causes = defaultdict(list)
        for cause, devices in power_points.items():
            for d in devices:
                causes[d].append(cause)
        distributors = set(PowerOutlet.objects.values_list('device_id', flat=True))  # PDU, UPS
        out = []
        for pk, total in PowerPort.objects.order_by().values_list('device_id').annotate(n=Count('pk')):
            k = self._dev(pk)
            supplied = sum(1 for p in self.device_power.get(k, ()) if p)
            common = sorted(causes[k], key=lambda c: self.reg.names[c])
            if supplied > 1 and common:
                out.append((k, 'common', _('%(n)s power supplies, but a common source') % {'n': supplied}, common))
            if supplied < total:
                out.append((k, 'undocumented', _('%(n)s of %(total)s power supplies without a documented source')
                            % {'n': total - supplied, 'total': total}, []))
            if total == 1 and pk not in distributors:
                out.append((k, 'single', _('only one power supply'), common))
        order = {'common': 0, 'undocumented': 1, 'single': 2}
        return sorted(out, key=lambda r: (order[r[1]], self.reg.names[r[0]]))

    def findings(self):
        """Documentation gaps that make the network result unreliable: [(text, object or None)]"""
        out = []
        if not self.settings.core_roles.exists():
            return out
        if not self.core:
            out.append((_('No device has one of the configured core roles.'), None))
            return out
        connected = network_depths(self.core, self.transit, self.net_links)
        for k in sorted(self.transit - set(connected), key=lambda k: self.reg.names[k]):
            text = (_('Forwarding device connected via network boundaries only, which are not followed: no path to the core.')
                    if self.boundaries.get(k) else
                    _('Forwarding device without a documented path to the core.'))
            out.append((text, self.reg.objs[k]))
        return out


def load_impact_graph(reg, settings, no_ha_tag=''):
    """Returns kwargs for engine.compute_impact (without seeds/scenario) plus data-quality findings."""
    infra = Infrastructure(reg, settings)
    findings = infra.findings()

    cluster_hosts = defaultdict(list)
    for d in Device.objects.filter(cluster__isnull=False).select_related('cluster'):
        cluster_hosts[reg(d.cluster)].append(reg(d))

    no_ha_tag = (no_ha_tag or '').strip()
    vms = []
    for vm in VirtualMachine.objects.select_related('cluster', 'device').prefetch_related('tags'):
        if no_ha_tag and vm.device is None and any(t.slug == no_ha_tag for t in vm.tags.all()):
            findings.append((_('VM %(vm)s is tagged "%(tag)s" but has no host – binding unknown.')
                             % {'vm': vm, 'tag': no_ha_tag}, vm))
        vms.append((reg(vm), reg(vm.cluster), reg(vm.device), vm.device is not None))

    groups = []
    for g in RedundancyGroup.objects.prefetch_related('members'):
        members = [reg(m.member) for m in g.members.all() if m.member is not None]
        groups.append((reg(g), members, g.min_active or 1))

    edges, broken = [], 0
    for e in Dependency.objects.all():
        if e.source is None or e.target is None:
            broken += 1
            continue
        edges.append((reg(e.source), reg(e.target), e.criticality or 'hard'))

    graph = dict(names=reg.names, feed_panel=infra.feed_panel, device_power=dict(infra.device_power),
                 device_links=dict(infra.device_links), cluster_hosts=dict(cluster_hosts), vms=vms,
                 groups=groups, edges=edges, core=infra.core, transit=infra.transit,
                 net_links=dict(infra.net_links), tunnels=dict(infra.tunnels), report_partial=settings.report_partial)
    return graph, broken, findings


def stack_seeds(reg, settings, devices):
    """{key: reason} of the devices that restart together with the maintained devices (virtual chassis)."""
    selected, result = {d.pk for d in devices}, {}
    for d in devices:
        if d.virtual_chassis is None or not settings.restarts_as_stack(d.virtual_chassis):
            continue
        reg(d.virtual_chassis)
        for member in d.virtual_chassis.members.exclude(pk__in=selected):
            result[reg(member)] = d.virtual_chassis
    return result


def load_tree_graph(reg, settings):
    """{key: [(neighbour_key, label)]} for "X requires Y"."""
    up = defaultdict(list)

    def edge(a, b, label):
        if a is not None and b is not None:
            up[a].append((b, label))

    types = dict(DependencyTypeChoices.CHOICES)
    from .choices import CriticalityChoices
    crit = {c[0]: c[1] for c in CriticalityChoices.CHOICES}
    for e in Dependency.objects.all():
        if e.source is None or e.target is None:
            continue
        edge(reg(e.source), reg(e.target), f'{types.get(e.type, e.type)} [{crit.get(e.criticality, e.criticality)}]')
    for g in RedundancyGroup.objects.prefetch_related('members'):
        for m in g.members.all():
            edge(reg(g), reg(m.member), _('member (min. %(n)s active)') % {'n': g.min_active})
    for vm in VirtualMachine.objects.select_related('cluster', 'device'):
        if vm.cluster:
            edge(reg(vm), reg(vm.cluster), _('runs in cluster'))
        if vm.device:
            edge(reg(vm), reg(vm.device), _('bound to host'))
    for d in Device.objects.filter(cluster__isnull=False).select_related('cluster'):
        edge(reg(d.cluster), reg(d), _('host'))
    infra = Infrastructure(reg, settings)
    for feed, panel in infra.feed_panel.items():
        edge(feed, panel, _('power panel'))
    for dev, ports in infra.device_power.items():
        for sources in ports:
            for source in sources:
                edge(dev, source, _('power'))
    for dev, peers in infra.uplinks().items():
        for peer in peers:
            tunnel = (dev, peer) in infra.tunnels or (peer, dev) in infra.tunnels
            edge(dev, peer, _('uplink (tunnel)') if tunnel else _('uplink (cabling)'))
    return {k: [(nb, str(label)) for nb, label in v] for k, v in up.items()}


SEED_MODELS = {  # form field / GET parameter -> model (parameter names are an interface, see README)
    'device': Device, 'virtualmachine': VirtualMachine, 'cluster': Cluster,
    'powerpanel': PowerPanel, 'powerfeed': PowerFeed, 'circuit': Circuit,
}
