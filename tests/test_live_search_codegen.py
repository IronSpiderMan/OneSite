"""Regression coverage for debounced list filtering."""

from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader
from sqlmodel import Field, SQLModel

from onesite.codegen.phases.introspect_models import _introspect_module
from onesite.codegen.phases.relationships import phase_resolve_relationships


TEMPLATE = (
    Path(__file__).parents[1]
    / "src"
    / "onesite"
    / "templates"
    / "codegen"
    / "frontend_page_list.tsx.j2"
)


def test_list_search_reacts_to_filter_changes_with_debounce():
    template = TEMPLATE.read_text(encoding="utf-8")

    assert "const searchListenerReady = useRef(false);" in template
    assert "const timer = setTimeout(applySearch, 300);" in template
    assert "}, [searchValues" in template
    assert 'onClick={applySearch}' not in template


def test_list_search_grid_and_fields_can_shrink_without_overflow():
    template = TEMPLATE.read_text(encoding="utf-8")

    assert "overflow-y-auto overflow-x-hidden" in template
    assert "sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4" in template
    assert "include 'frontend_list_filter_control.tsx.j2'" in template
    template = (TEMPLATE.parent / "frontend_list_filter_control.tsx.j2").read_text(encoding="utf-8")
    assert "grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]" in template
    assert 'className="min-w-0 space-y-2"' in template


def test_foreign_key_filter_restores_the_selected_option_label():
    class FilterConnector(SQLModel, table=True):
        __tablename__ = "filter_connector"
        id: int | None = Field(default=None, primary_key=True)
        title: str

    class FilterDevice(SQLModel, table=True):
        __tablename__ = "filter_device"
        id: int | None = Field(default=None, primary_key=True)
        connector_id: int = Field(
            foreign_key="filter_connector.id",
            sa_column_kwargs={"info": {"site_props": {"is_search_field": True}}},
        )

    models = _introspect_module(SimpleNamespace(
        FilterConnector=FilterConnector, FilterDevice=FilterDevice,
    ), "filter_device")
    phase_resolve_relationships(models)
    device = next(model for model in models if model.name == "FilterDevice")
    env = Environment(loader=FileSystemLoader(TEMPLATE.parent))
    source = env.get_template(TEMPLATE.name).render(model=device)

    assert "onLabelChange={(label, value) => setSearchLabels" in source
    assert "label: String(item.title || item.id)" in source
    assert "valueLabels={searchLabels['connector_id']}" in source
    assert "return store.canRestoreList(scopeFilters) ? store.listSearchLabels : {};" in source
    assert "setSearchLabels(store.canRestoreList(scopeFilters) ? store.listSearchLabels : {});" in source
    assert "setListSearchValues(searchValues, searchLabels);" in source
    assert "setSearchLabels({});" in source
