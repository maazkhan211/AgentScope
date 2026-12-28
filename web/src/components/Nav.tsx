import { useEffect, useRef, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { ThemeToggle } from "./ThemeToggle";
import { ALL, MORE, PRIMARY, inMore, type NavItem } from "../lib/nav";

const link = ({ isActive }: { isActive: boolean }) => `text-sm ${isActive ? "text-fg" : "text-mute hover:text-fg"}`;
const item = ({ isActive }: { isActive: boolean }) =>
  `block rounded-md px-3 py-2 text-sm ${isActive ? "bg-line text-fg" : "text-mute hover:bg-line hover:text-fg"}`;

/** A button that opens a panel of links. Closes on Escape (focus returns to the button), on a click outside, and on navigation. */
function Disclosure({ label, items, current, className = "" }: { label: string; items: readonly NavItem[]; current: boolean; className?: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const btn = useRef<HTMLButtonElement>(null);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); btn.current?.focus(); } };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const id = `nav-${label.toLowerCase()}`;
  return (
    <div ref={box} className={`relative ${className}`}>
      <button
        ref={btn} type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}
        className={`flex items-center gap-1 rounded-md text-sm ${current ? "text-fg" : "text-mute hover:text-fg"}`}
      >
        {label}
        <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true" className={open ? "rotate-180" : ""}><path d="M1 3l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>
      </button>
      {open && (
        <ul id={id} className="absolute left-0 top-full z-20 mt-2 max-h-[calc(100vh-5rem)] min-w-44 overflow-y-auto rounded-lg border border-line bg-panel p-1 shadow-lg">
          {items.map(([to, text]) => (
            <li key={to}><NavLink to={to} className={item}>{text}</NavLink></li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function Nav() {
  const { pathname } = useLocation();
  return (
    <nav className="sticky top-0 z-10 border-b border-line bg-ink/90 backdrop-blur" aria-label="Main">
      <div className="mx-auto flex max-w-6xl items-center gap-x-6 px-5 py-3">
        <NavLink to="/" className="flex shrink-0 items-center gap-2 font-semibold">
          <span className="grid h-6 w-6 place-items-center rounded-md bg-accent"><span className="h-3 w-3 rounded-full border-2 border-accent-fg" /></span>
          AgentScope
        </NavLink>
        <div className="hidden items-center gap-x-6 lg:flex">
          {PRIMARY.map(([to, text]) => <NavLink key={to} to={to} className={link}>{text}</NavLink>)}
          <Disclosure label="More" items={MORE} current={inMore(pathname)} />
        </div>
        <Disclosure label="Menu" items={ALL} current={pathname !== "/"} className="lg:hidden" />
        <a className="ml-auto text-sm text-mute hover:text-fg" href="https://github.com/maazkhan211/AgentScope">GitHub</a>
        <ThemeToggle />
      </div>
    </nav>
  );
}
