import { useState } from "react";

// Цветные метки на карточке (как в Тендерплане) — цвет не хранится отдельно,
// а честно выводится из текста метки (один и тот же текст всегда даёт один
// и тот же цвет), поэтому не нужно городить отдельную таблицу "метка -> цвет".
const PALETTE = ["#f97316", "#22c55e", "#3b82f6", "#a855f7", "#ec4899", "#14b8a6", "#eab308", "#ef4444"];

function colorFor(label) {
  let hash = 0;
  for (let i = 0; i < label.length; i += 1) hash = (hash * 31 + label.charCodeAt(i)) >>> 0;
  return PALETTE[hash % PALETTE.length];
}

export default function LabelChips({ labels, onChange }) {
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState("");

  const commit = () => {
    const value = draft.trim();
    setDraft("");
    setAdding(false);
    if (!value || labels.includes(value)) return;
    onChange([...labels, value]);
  };

  const remove = (label) => onChange(labels.filter((l) => l !== label));

  return (
    <div className="label-chips" draggable={false} onMouseDown={(e) => e.stopPropagation()}>
      {labels.map((label) => (
        <span key={label} className="label-chip" style={{ background: colorFor(label) }}>
          {label}
          <button type="button" className="label-chip__remove" onClick={() => remove(label)} title="Убрать метку">
            ×
          </button>
        </span>
      ))}
      {adding ? (
        <input
          autoFocus
          className="label-chip__input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") {
              setDraft("");
              setAdding(false);
            }
          }}
          placeholder="метка"
        />
      ) : (
        <button type="button" className="label-chip label-chip--add" onClick={() => setAdding(true)}>
          + метка
        </button>
      )}
    </div>
  );
}
