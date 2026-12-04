import csv

from django.apps import apps
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views import View

from dcim.models import Device, Interface
from extras.ui.panels import CustomFieldsPanel, TagsPanel
from netbox.ui import attrs, layout
from netbox.ui.panels import CommentsPanel, ObjectAttributesPanel, ObjectsTablePanel
from netbox.views import generic
from utilities.views import ViewTab, register_model_view

from . import filtersets, forms, tables
from .choices import DEPENDENCY_MODELS, ScenarioChoices
from .engine import COLLAPSED, OUTAGE, build_tree, compute_impact, find_cycles, invert, level_text
from .graph import SEED_MODELS, Infrastructure, Registry, endpoints, load_impact_graph, load_tree_graph, stack_seeds
from .models import (Application, BusinessProcess, Dependency, DependencySettings, RedundancyGroup,
                     RedundancyGroupMember)

PERM_VIEW = 'netbox_dependencies.view_dependency'


# ---------------------------------------------------------------------------
# Detail panels
# ---------------------------------------------------------------------------

class BusinessProcessPanel(ObjectAttributesPanel):
    name = attrs.TextAttr('name')
    owner = attrs.RelatedObjectAttr('owner', linkify=True, label=gettext_lazy('Process owner'))
    criticality = attrs.ChoiceAttr('criticality')
    rto_hours = attrs.NumericAttr('rto_hours', label=gettext_lazy('RTO (hours)'))
    rpo_hours = attrs.NumericAttr('rpo_hours', label=gettext_lazy('RPO (hours)'))
    mtpd_hours = attrs.NumericAttr('mtpd_hours', label=gettext_lazy('MTPD (hours)'))
    nis2_relevant = attrs.BooleanAttr('nis2_relevant', label=gettext_lazy('NIS2 relevant'))
    bia_reference = attrs.TextAttr('bia_reference', label=gettext_lazy('BIA reference'))
    description = attrs.TextAttr('description')


class ApplicationPanel(ObjectAttributesPanel):
    name = attrs.TextAttr('name')
    vendor = attrs.TextAttr('vendor')
    owner = attrs.RelatedObjectAttr('owner', linkify=True, label=gettext_lazy('Application owner'))
    criticality = attrs.ChoiceAttr('criticality')
    description = attrs.TextAttr('description')


class RedundancyGroupPanel(ObjectAttributesPanel):
    name = attrs.TextAttr('name')
    min_active = attrs.NumericAttr('min_active', label=gettext_lazy('Minimum active'))
    description = attrs.TextAttr('description')


class RedundancyGroupMemberPanel(ObjectAttributesPanel):
    group = attrs.RelatedObjectAttr('group', linkify=True)
    member = attrs.GenericForeignKeyAttr('member', linkify=True, label=gettext_lazy('Member'))


class DependencyPanel(ObjectAttributesPanel):
    source = attrs.GenericForeignKeyAttr('source', linkify=True, label=gettext_lazy('Source (depends on the target)'))
    type = attrs.ChoiceAttr('type')
    target = attrs.GenericForeignKeyAttr('target', linkify=True, label=gettext_lazy('Target (is required)'))
    criticality = attrs.ChoiceAttr('criticality')
    comment = attrs.TextAttr('comment')


def _crud(model, *, filterset, filterset_form, table, form, panel, import_form=None, bottom=None,
          template_name='generic/object.html'):
    """Register list/detail/add/edit/delete/bulk views for a model (NetBox 4.7 pattern)."""
    name = model.__name__

    @register_model_view(model, 'list', path='', detail=False)
    class ListView(generic.ObjectListView):
        queryset = model.objects.all()
    ListView.filterset, ListView.filterset_form, ListView.table = filterset, filterset_form, table

    @register_model_view(model)
    class DetailView(generic.ObjectView):
        queryset = model.objects.all()
        layout = layout.SimpleLayout(left_panels=[panel(), TagsPanel()],
                                     right_panels=[CommentsPanel(), CustomFieldsPanel()] if hasattr(model, 'comments')
                                     else [CustomFieldsPanel()],
                                     bottom_panels=bottom or [])
    DetailView.template_name = template_name  # without it NetBox expects a template <app>/<model>.html

    @register_model_view(model, 'add', detail=False)
    @register_model_view(model, 'edit')
    class EditView(generic.ObjectEditView):
        queryset = model.objects.all()
    EditView.form = form

    @register_model_view(model, 'delete')
    class DeleteView(generic.ObjectDeleteView):
        queryset = model.objects.all()

    @register_model_view(model, 'bulk_delete', path='delete', detail=False)
    class BulkDeleteView(generic.BulkDeleteView):
        queryset = model.objects.all()
    BulkDeleteView.filterset, BulkDeleteView.table = filterset, table

    if import_form:
        @register_model_view(model, 'bulk_import', path='import', detail=False)
        class BulkImportView(generic.BulkImportView):
            queryset = model.objects.all()
        BulkImportView.model_form = import_form

    for cls in (ListView, DetailView, EditView, DeleteView, BulkDeleteView):
        cls.__name__ = cls.__qualname__ = f'{name}{cls.__name__}'


def _deps_panel(title, field):
    return ObjectsTablePanel('netbox_dependencies.dependency', title=title, filters={
        f'{field}_type': lambda ctx: ctx['object']._meta.label_lower, f'{field}_id': lambda ctx: ctx['object'].pk})


_REQUIRES = _deps_panel(gettext_lazy('Requires'), 'source')
_REQUIRED_BY = _deps_panel(gettext_lazy('Required by'), 'target')

_crud(BusinessProcess, filterset=filtersets.BusinessProcessFilterSet, filterset_form=forms.BusinessProcessFilterForm,
      table=tables.BusinessProcessTable, form=forms.BusinessProcessForm, panel=BusinessProcessPanel,
      import_form=forms.BusinessProcessImportForm, bottom=[_REQUIRES],
      template_name='netbox_dependencies/object_with_analysis.html')
_crud(Application, filterset=filtersets.ApplicationFilterSet, filterset_form=forms.ApplicationFilterForm,
      table=tables.ApplicationTable, form=forms.ApplicationForm, panel=ApplicationPanel,
      import_form=forms.ApplicationImportForm, bottom=[_REQUIRES, _REQUIRED_BY],
      template_name='netbox_dependencies/object_with_analysis.html')
_crud(RedundancyGroup, filterset=filtersets.RedundancyGroupFilterSet, filterset_form=forms.RedundancyGroupFilterForm,
      table=tables.RedundancyGroupTable, form=forms.RedundancyGroupForm, panel=RedundancyGroupPanel,
      import_form=forms.RedundancyGroupImportForm,
      bottom=[ObjectsTablePanel('netbox_dependencies.redundancygroupmember', title=gettext_lazy('Members'),
                                filters={'group_id': lambda ctx: ctx['object'].pk}), _REQUIRES, _REQUIRED_BY],
      template_name='netbox_dependencies/redundancygroup.html')
_crud(RedundancyGroupMember, filterset=filtersets.RedundancyGroupMemberFilterSet,
      filterset_form=forms.RedundancyGroupMemberFilterForm, table=tables.RedundancyGroupMemberTable,
      form=forms.RedundancyGroupMemberForm, panel=RedundancyGroupMemberPanel)
_crud(Dependency, filterset=filtersets.DependencyFilterSet, filterset_form=forms.DependencyFilterForm,
      table=tables.DependencyTable, form=forms.DependencyForm, panel=DependencyPanel)


# ---------------------------------------------------------------------------
# Analysis views
# ---------------------------------------------------------------------------

def visible(user, objs):
    """Keys of objects the user may view. The analysis runs on the whole graph, but only visible
    objects are shown (names of hidden objects are not disclosed)."""
    allowed = set()
    by_model = {}
    for k, obj in objs.items():
        by_model.setdefault(type(obj), []).append((k, obj.pk))
    for model, items in by_model.items():
        ok = set(model.objects.restrict(user, 'view').filter(pk__in=[pk for _k, pk in items])
                 .values_list('pk', flat=True))
        allowed.update(k for k, pk in items if pk in ok)
    return allowed


def visible_objects(user, objs):
    """Subset of objs (model instances) the user may view."""
    reg = Registry()
    keys = {reg(o): o for o in objs}
    ok = visible(user, reg.objs)
    return {o for k, o in keys.items() if k in ok}


def csv_safe(value):
    """Prevent CSV/formula injection when the export is opened in a spreadsheet."""
    value = str(value)
    return "'" + value if value[:1] in ('=', '+', '-', '@', '\t', '\r') else value


class SettingsView(View):
    """The settings change the result of every analysis - superusers only."""
    template_name = 'netbox_dependencies/settings.html'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_superuser:
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)

    def get(self, request):
        settings = DependencySettings.load()
        return render(request, self.template_name, {'form': forms.DependencySettingsForm(instance=settings)})

    def post(self, request):
        settings = DependencySettings.load()
        settings.snapshot()
        form = forms.DependencySettingsForm(request.POST, instance=settings)
        if form.is_valid():
            form.save()
            messages.success(request, _('Settings saved.'))
            return redirect('plugins:netbox_dependencies:settings')
        return render(request, self.template_name, {'form': form})


class ImpactView(PermissionRequiredMixin, View):
    permission_required = PERM_VIEW
    template_name = 'netbox_dependencies/impact.html'

    def get(self, request):
        settings = DependencySettings.load()
        form = forms.ImpactForm(request.GET or None, user=request.user, settings=settings)
        ctx = {'form': form, 'network_configured': settings.core_roles.exists()}
        if form.is_bound and form.is_valid():
            seeds_objs = [o for field in SEED_MODELS for o in form.cleaned_data[field]]
            if seeds_objs:
                ctx.update(self.analyse(request, form.cleaned_data, seeds_objs, settings))
                if request.GET.get('export') == 'csv':
                    return self.csv(ctx)
            else:
                ctx['no_seeds'] = True
        return render(request, self.template_name, ctx)

    def analyse(self, request, data, seeds_objs, settings):
        reg = Registry()
        seeds = [reg(o) for o in seeds_objs]
        graph, broken, findings = load_impact_graph(reg, settings, data.get('no_ha_tag'))
        stack = {}
        if data['scenario'] == ScenarioChoices.MAINTENANCE:
            stack = stack_seeds(reg, settings, [o for o in seeds_objs if isinstance(o, Device)])
        qdevice = data.get('qdevice_votes') or 0
        show = visible(request.user, reg.objs)
        # reasons and hints name the causing objects - mask the ones the user may not see
        hidden_name = _('(hidden object)')
        graph['names'] = {k: (name if k in show else hidden_name) for k, name in reg.names.items()}
        state, reason, hints = compute_impact(
            seeds + list(stack), scenario=data['scenario'], qdevice_votes=qdevice,
            seed_reasons={k: _('restarts together with stack %(name)s') % {'name': graph['names'][reg(vc)]}
                          for k, vc in stack.items()}, **graph)
        proc, app = BusinessProcess._meta.label_lower, Application._meta.label_lower

        def rows(pred):
            keys = sorted((k for k in state if pred(k) and k in show), key=lambda k: (-state[k], reg.names[k]))
            return [{'obj': reg.objs[k], 'level': state[k], 'level_text': level_text(state[k]),
                     'outage': state[k] == OUTAGE, 'reason': reason[k],
                     'type': reg.objs[k]._meta.verbose_name} for k in keys]

        # data quality
        quality = [f for f in findings if f[1] is None or reg(f[1]) in show]
        if broken:
            quality.append((_('%(n)s dependency(ies) without source/target.') % {'n': broken}, None))
        for comp in find_cycles(graph['edges']):
            if all(k in show for k in comp):
                quality.append((_('Cycle in dependencies: %(path)s') % {'path': ' → '.join(reg.names[k] for k in comp)},
                                None))
        for cl, hosts in graph['cluster_hosts'].items():
            if len(hosts) < 3 and not qdevice and cl in show:
                quality.append((_('Cluster %(cl)s has only %(n)s host(s) in NetBox and no QDevice – a host outage '
                                  'means quorum loss. Are hosts missing in NetBox?')
                                % {'cl': reg.names[cl], 'n': len(hosts)}, reg.objs[cl]))
        for vm, cl, dev, _bound in graph['vms']:
            if cl is None and dev is None and vm in show:
                quality.append((_('VM %(vm)s has neither cluster nor host.') % {'vm': reg.names[vm]}, reg.objs[vm]))

        hidden = sum(1 for k in state if k not in show)
        return {
            'scenario_label': dict(ScenarioChoices.CHOICES)[data['scenario']],
            'seed_objs': [reg.objs[k] for k in seeds],
            'processes': rows(lambda k: k[0] == proc),
            'applications': rows(lambda k: k[0] == app),
            'others': rows(lambda k: k[0] not in (proc, app) and k not in seeds),
            'hints': hints, 'quality': quality, 'hidden': hidden, 'analysed': True,
        }

    def csv(self, ctx):
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="impact-analysis.csv"'
        writer = csv.writer(response, delimiter=';')
        writer.writerow([_('Level'), _('Type'), _('Object'), _('Reason')])
        for group in ('processes', 'applications', 'others'):
            for r in ctx[group]:
                writer.writerow([csv_safe(v) for v in (r['level_text'], r['type'], r['obj'], r['reason'])])
        return response


class RedundancyView(PermissionRequiredMixin, View):
    """Where is redundancy missing or only apparent? Derived from cabling, stacks and power."""
    permission_required = PERM_VIEW
    template_name = 'netbox_dependencies/redundancy.html'

    def get(self, request):
        settings = DependencySettings.load()
        form = forms.RedundancyForm(request.GET or None, user=request.user)
        data = form.cleaned_data if form.is_bound and form.is_valid() else {'role': [], 'site': []}
        roles, sites = {r.pk for r in data['role']}, {s.pk for s in data['site']}

        reg = Registry()
        infra = Infrastructure(reg, settings)
        points = infra.single_points()
        power = infra.power_findings(points['power'])
        gaps = infra.findings()
        show = visible(request.user, reg.objs)

        def selected(k):
            d = reg.objs[k]
            return (not roles or d.role_id in roles) and (not sites or d.site_id in sites)

        labels = {'power': _('Power'), 'network': _('Network')}
        causes = []
        for kind, result in points.items():
            for cause, devices in result.items():
                devices = [d for d in devices if selected(d)]
                shown = sorted((d for d in devices if d in show), key=lambda d: reg.names[d])
                if shown:
                    causes.append({
                        'kind': labels[kind], 'obj': reg.objs[cause] if cause in show else None, 'count': len(devices),
                        'devices': [reg.objs[d] for d in shown], 'hidden': len(devices) - len(shown),
                        'impact_url': impact_url([reg.objs[cause]]) if cause in show else None})
        causes.sort(key=lambda r: (-r['count'], str(r['obj'] or '')))
        ctx = {
            'form': form, 'network_configured': settings.core_roles.exists(), 'causes': causes,
            'power': [{'obj': reg.objs[k], 'kind': kind, 'text': text,
                       'sources': [reg.objs[s] for s in sources if s in show],
                       'hidden': sum(1 for s in sources if s not in show)}
                      for k, kind, text, sources in power if k in show and selected(k)],
            'gaps': [g for g in gaps if g[1] is None or (reg(g[1]) in show and selected(reg(g[1])))],
        }
        return self.csv(ctx) if request.GET.get('export') == 'csv' else render(request, self.template_name, ctx)

    def csv(self, ctx):
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="redundancy-check.csv"'
        writer = csv.writer(response, delimiter=';')
        hidden = _('(hidden object)')
        writer.writerow([_('Area'), _('Object'), _('Finding'), _('Details')])
        rows = [(r['kind'], r['obj'] or hidden, _('single point of failure'),
                 ', '.join([str(d) for d in r['devices']] + [hidden] * bool(r['hidden']))) for r in ctx['causes']]
        rows += [(_('Power'), r['obj'], r['text'],
                  ', '.join([str(s) for s in r['sources']] + [hidden] * bool(r['hidden']))) for r in ctx['power']]
        rows += [(_('Network'), obj or '', text, '') for text, obj in ctx['gaps']]
        for row in rows:
            writer.writerow([csv_safe(v) for v in row])
        return response


ALLOWED_TREE_MODELS = {f'{a}.{m}' for a, m in DEPENDENCY_MODELS}


class TreeView(PermissionRequiredMixin, View):
    permission_required = PERM_VIEW
    template_name = 'netbox_dependencies/tree.html'

    def get(self, request, app_label, model, pk):
        if f'{app_label}.{model}' not in ALLOWED_TREE_MODELS:
            raise Http404
        Model = apps.get_model(app_label, model)
        obj = get_object_or_404(Model.objects.restrict(request.user, 'view'), pk=pk)
        form = forms.TreeForm(request.GET or None)
        data = form.cleaned_data if form.is_bound and form.is_valid() else {'depth': 4, 'cabling': True}
        if not request.GET:
            data['cabling'] = True

        reg = Registry()
        start = reg(obj)
        up = load_tree_graph(reg, DependencySettings.load())
        down = invert(up)
        show = visible(request.user, reg.objs)
        depth = data.get('depth') or 4

        def section(adj):
            out = []
            for d, k, label, marker in build_tree(start, adj, depth):
                if marker == COLLAPSED:
                    keys = [x for x in k if x in show]
                    out.append({'depth': d, 'label': label, 'marker': marker, 'collapsed': [reg.objs[x] for x in keys],
                                'hidden': len(k) - len(keys)})
                elif k in show:
                    out.append({'depth': d, 'label': label, 'marker': marker, 'obj': reg.objs[k]})
                else:
                    out.append({'depth': d, 'label': label, 'marker': 'hidden'})
            return out

        cabling = []
        if data.get('cabling') and isinstance(obj, Device):
            for itf in Interface.objects.restrict(request.user, 'view').filter(device=obj, cable__isnull=False):
                for ep in endpoints(itf):
                    peer = getattr(ep, 'device', None) or getattr(ep, 'circuit', None)
                    if peer is not None and reg(peer) in visible(request.user, {reg(peer): peer}):
                        cabling.append({'interface': itf, 'peer': peer, 'endpoint': ep})

        return render(request, self.template_name, {
            'object': obj, 'form': form, 'requires': section(up), 'required_by': section(down), 'cabling': cabling,
            'is_device': isinstance(obj, Device),
        })


def tree_url(obj):
    from django.urls import reverse
    return reverse('plugins:netbox_dependencies:tree', args=[obj._meta.app_label, obj._meta.model_name, obj.pk])


def impact_url(objs, scenario=ScenarioChoices.OUTAGE):
    """Link to the impact analysis with the objects preselected (used by other plugins, see README)."""
    from urllib.parse import urlencode

    from django.urls import reverse
    params = [('scenario', scenario)] + [(o._meta.model_name, o.pk) for o in objs
                                         if o._meta.model_name in SEED_MODELS]
    return f"{reverse('plugins:netbox_dependencies:impact')}?{urlencode(params)}"


def content_type_of(obj):
    return ContentType.objects.get_for_model(obj)


# ---------------------------------------------------------------------------
# Dependencies on core objects: summary card (template_content) + "Dependencies" tab
# ---------------------------------------------------------------------------

CORE_MODELS = ['circuits.circuit', 'dcim.device', 'dcim.powerfeed', 'dcim.powerpanel', 'ipam.service',
               'virtualization.cluster', 'virtualization.virtualmachine']


def object_dependencies(obj, user):
    """Dependencies of obj the user may see; the other end's name is never disclosed without view permission."""
    from django.db.models import Q
    ct = content_type_of(obj)
    deps = Dependency.objects.restrict(user, 'view').filter(
        Q(source_type=ct, source_id=obj.pk) | Q(target_type=ct, target_id=obj.pk))
    requires = [d for d in deps if (d.source_type_id, d.source_id) == (ct.pk, obj.pk)]
    required_by = [d for d in deps if (d.target_type_id, d.target_id) == (ct.pk, obj.pk)]
    others = {d.target for d in requires if d.target is not None} | {d.source for d in required_by if d.source is not None}
    shown = visible_objects(user, others)
    hidden = sum(1 for d in requires if d.target not in shown) + sum(1 for d in required_by if d.source not in shown)
    return {
        'requires': [d for d in requires if d.target in shown],
        'required_by': [d for d in required_by if d.source in shown],
        'hidden': hidden, 'tree_url': tree_url(obj), 'add_ct': f'{ct.pk}',
        'impact_url': impact_url([obj]) if obj._meta.model_name in SEED_MODELS else None,
    }


def derived_dependencies(device, user):
    """What the plugin derives for a device from cabling, stacks and power (nothing of it is stored)."""
    settings = DependencySettings.load()
    reg = Registry()
    infra = Infrastructure(reg, settings)
    k = reg(device)
    points = infra.single_points()
    findings = [text for dev, _kind, text, _sources in infra.power_findings(points['power']) if dev == k]
    show = visible(user, reg.objs)

    def split(keys):
        keys = sorted(set(keys), key=lambda x: reg.names[x])
        return {'objs': [reg.objs[x] for x in keys if x in show], 'hidden': sum(1 for x in keys if x not in show)}
    return {
        'network_configured': settings.core_roles.exists(),
        'is_core': k in infra.core,
        'uplinks': split(infra.uplinks().get(k, ())),
        'boundaries': split(infra.boundaries.get(k, ())),
        'power_sources': split(s for port in infra.device_power.get(k, ()) for s in port),
        'power_findings': findings,
        'single_points': split(c for result in points.values() for c, devices in result.items() if k in devices),
    }


def _register_tab(model):
    @register_model_view(model, 'dependencies', path='dependencies')
    class ObjectDependenciesView(generic.ObjectView):
        queryset = model.objects.all()
        additional_permissions = [PERM_VIEW]
        template_name = 'netbox_dependencies/object_dependencies.html'
        tab = ViewTab(label=gettext_lazy('Dependencies'), permission=PERM_VIEW, weight=2500)

        def get_extra_context(self, request, instance):
            ctx = object_dependencies(instance, request.user)
            if isinstance(instance, Device):
                ctx['derived'] = derived_dependencies(instance, request.user)
            return ctx
    ObjectDependenciesView.__name__ = ObjectDependenciesView.__qualname__ = f'{model.__name__}DependenciesView'


for _label in CORE_MODELS:
    _register_tab(apps.get_model(_label))
