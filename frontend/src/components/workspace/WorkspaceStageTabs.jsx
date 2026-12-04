import { TABS } from "../../constants/workboard.js";

// Сводные этапы на главном экране. Это не статусы пользовательской доски
// «Мои тендеры»: здесь показываются только агрегированные количества по
// трём этапам процесса закупки.
export default function WorkspaceStageTabs({ savedTenders, enabledCodes }) {
  const visibleTabs = TABS.filter((tab) => enabledCodes.includes(tab.code));

  if (visibleTabs.length === 0) return null;

  const countFor = (tab) => savedTenders.filter((item) => item.stage === tab.code).length;

  return (
    <div className="workspace-stage-tabs" aria-label="Этапы закупок">
      {visibleTabs.map((tab) => (
        <div key={tab.code} className="workspace-stage-tabs__item">
          {tab.label}
          <span className="kanban__count">{countFor(tab)}</span>
        </div>
      ))}
    </div>
  );
}
