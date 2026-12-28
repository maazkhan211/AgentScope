/** Site navigation, split so the bar stays on one line: a few main pages, the rest under "More". */
export type NavItem = readonly [path: string, label: string];

export const PRIMARY: readonly NavItem[] = [
  ["/findings", "Findings"],
  ["/leaderboard", "Leaderboard"],
  ["/arena", "Arena"],
  ["/break", "Break Lab"],
  ["/prompt-lab", "Prompt Lab"],
  ["/methodology", "Methodology"],
];

export const MORE: readonly NavItem[] = [
  ["/frontier", "Frontier"],
  ["/portfolio", "Portfolio"],
  ["/failures", "Failures"],
  ["/changelog", "Changelog"],
  ["/badges", "Badges"],
];

export const ALL: readonly NavItem[] = [...PRIMARY, ...MORE];

/** True when `pathname` is on one of the pages under "More" (so the button can show it is current). */
export const inMore = (pathname: string) => MORE.some(([p]) => pathname === p || pathname.startsWith(`${p}/`));
