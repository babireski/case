/** Header links between the dashboard and the settings screen. */
import type { MouseEvent } from "react";
import "./Navigation.css";

/** Path of the dashboard. */
export const DASHBOARD_PATH = "/";

/** Path of the settings screen. */
export const SETTINGS_PATH = "/settings";

/** Props of {@link Navigation}. */
export interface NavigationProps {
  /** Path of the screen being shown. */
  current: string;
  /** Called with the target path when a link is followed without opening a new tab. */
  onNavigate: (path: string) => void;
}

const LINKS = [
  { path: DASHBOARD_PATH, label: "Painel" },
  { path: SETTINGS_PATH, label: "Configurações" },
];

/** Links "Painel" and "Configurações". Plain clicks navigate in the page; others keep the browser default. */
export function Navigation({ current, onNavigate }: NavigationProps) {
  function follow(event: MouseEvent<HTMLAnchorElement>, path: string) {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    onNavigate(path);
  }

  return (
    <nav aria-label="Principal" className="main-navigation">
      {LINKS.map((link) => (
        <a
          key={link.path}
          href={link.path}
          className={link.path === current ? "nav-link nav-link-current" : "nav-link"}
          aria-current={link.path === current ? "page" : undefined}
          onClick={(event) => follow(event, link.path)}
        >
          {link.label}
        </a>
      ))}
    </nav>
  );
}
