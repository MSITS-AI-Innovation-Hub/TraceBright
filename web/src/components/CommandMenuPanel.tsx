// The command menu's panel, loaded the first time the menu opens.
import { useEffect, useId, useMemo, useRef, useState } from "react";
import { allCommands, type Command } from "../lib/commands";
import { Icon } from "./Icon";

export default function Menu({ onClose }: { onClose: (run?: Command) => void }) {
  const [query, setQuery] = useState("");
  const [at, setAt] = useState(0);
  const commands = useMemo(() => allCommands(), []);
  const words = query.trim().toLowerCase();
  const shown = commands.filter((c) => !words || `${c.group} ${c.label}`.toLowerCase().includes(words));
  const ids = useId();
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLUListElement>(null);

  useEffect(() => input.current?.focus(), []);
  useEffect(() => setAt(0), [query]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${at}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [at]);

  let group = "";
  return (
    <div className="menu-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="menu" role="dialog" aria-modal="true" aria-label="Commands">
        <div className="menu-search">
          <Icon name="find" />
          <input
            ref={input}
            role="combobox"
            aria-expanded="true"
            aria-controls={`${ids}-list`}
            aria-activedescendant={shown[at] ? `${ids}-${at}` : undefined}
            aria-label="Type a command or a section"
            placeholder="Type a command or a section…"
            autoComplete="off"
            spellCheck={false}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                e.preventDefault();
                if (shown.length) setAt((i) => (i + (e.key === "ArrowDown" ? 1 : -1) + shown.length) % shown.length);
              } else if (e.key === "Enter") {
                e.preventDefault();
                if (shown[at]) onClose(shown[at]);
              } else if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
                onClose();
              } else if (e.key === "Tab") e.preventDefault();
            }}
          />
          <kbd>Esc</kbd>
        </div>
        <ul className="menu-list" id={`${ids}-list`} role="listbox" aria-label="Commands" ref={list}>
          {shown.length === 0 && <li className="menu-empty">Nothing matches. Try fewer letters.</li>}
          {shown.map((c, i) => {
            const head = c.group !== group;
            group = c.group;
            return (
              <li key={`${c.group}-${c.label}`} role="presentation">
                {head && (
                  <p className="menu-group" aria-hidden="true">
                    {c.group}
                  </p>
                )}
                <div
                  id={`${ids}-${i}`}
                  data-index={i}
                  role="option"
                  aria-selected={i === at}
                  className={`menu-item${i === at ? " is-on" : ""}`}
                  onMouseMove={() => i !== at && setAt(i)}
                  onClick={() => onClose(c)}
                >
                  <span>{c.label}</span>
                  {c.keys && <kbd>{c.keys}</kbd>}
                </div>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}
