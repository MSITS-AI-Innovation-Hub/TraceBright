// A button that opens a small menu under it: the request box's + and its mode. Arrow keys move through the
// items, Escape closes it and gives the focus back, a click outside closes it.
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

interface Props {
  /** The button's name for a screen reader; it begins with the words the button shows. */
  label: string;
  /** What the button shows. */
  face: ReactNode;
  className?: string;
  title?: string;
  menuLabel: string;
  /** A quiet line under the items, outside the menu itself, read as the menu's description. */
  foot?: ReactNode;
  /** The items: `menuitem` or `menuitemradio` buttons. `close` shuts the menu and focuses the button again. */
  children: (close: () => void) => ReactNode;
}

const ITEMS = '[role="menuitem"], [role="menuitemradio"]';

export function MenuButton({ label, face, className, title, menuLabel, foot, children }: Props) {
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const id = useId();

  const close = () => {
    setOpen(false);
    button.current?.focus();
  };

  useEffect(() => {
    if (!open) return;
    const box = menu.current;
    (box?.querySelector<HTMLElement>('[aria-checked="true"]') ?? box?.querySelector<HTMLElement>(ITEMS))?.focus();
    const outside = (e: PointerEvent) => {
      const target = e.target as Node;
      if (!box?.contains(target) && !button.current?.contains(target)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  function keys(e: KeyboardEvent<HTMLDivElement>) {
    const items = Array.from(menu.current?.querySelectorAll<HTMLElement>(ITEMS) ?? []);
    const at = items.indexOf(document.activeElement as HTMLElement);
    const go = (i: number) => {
      e.preventDefault();
      items[(i + items.length) % items.length]?.focus();
    };
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === "ArrowDown") go(at + 1);
    else if (e.key === "ArrowUp") go(at - 1);
    else if (e.key === "Home") go(0);
    else if (e.key === "End") go(items.length - 1);
    else if (e.key === "Tab") setOpen(false);
  }

  return (
    <span className="dd-anchor">
      <button
        ref={button}
        type="button"
        className={className}
        title={title}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && !open) {
            e.preventDefault();
            setOpen(true);
          }
        }}
      >
        {face}
      </button>
      {open && (
        <div ref={menu} className="dd" onKeyDown={keys}>
          <div id={id} role="menu" aria-label={menuLabel} aria-describedby={foot ? `${id}-foot` : undefined}>
            {children(close)}
          </div>
          {foot && (
            <p id={`${id}-foot`} className="dd-foot">
              {foot}
            </p>
          )}
        </div>
      )}
    </span>
  );
}
