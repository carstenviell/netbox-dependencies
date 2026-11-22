from netbox.plugins import PluginTemplateExtension

from .views import CORE_MODELS, PERM_VIEW, object_dependencies


class DependencyPanel(PluginTemplateExtension):
    models = CORE_MODELS

    def left_page(self):
        obj, user = self.context['object'], self.context['request'].user
        if not user.has_perm(PERM_VIEW):
            return ''
        return self.render('netbox_dependencies/inc/object_summary.html',
                           extra_context=object_dependencies(obj, user))


template_extensions = [DependencyPanel]
