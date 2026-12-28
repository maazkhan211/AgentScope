import { NavLink, Route, Routes } from "react-router-dom";
import { ThemeToggle } from "./components/ThemeToggle";
import Home from "./pages/Home";
import LeaderboardPage from "./pages/Leaderboard";
import RunPage from "./pages/Run";
import Pareto from "./pages/Pareto";
import BreakLab from "./pages/BreakLab";
import Badges from "./pages/Badges";
import Failures from "./pages/Failures";
import Changelog from "./pages/Changelog";
import PromptLab from "./pages/PromptLab";
import Findings from "./pages/Findings";
import Portfolio from "./pages/Portfolio";
import Arena from "./pages/Arena";
import Methodology from "./pages/Methodology";

const links = [
  ["/findings", "Findings"],
  ["/leaderboard", "Leaderboard"],
  ["/frontier", "Frontier"],
  ["/break", "Break Lab"],
  ["/portfolio", "Portfolio"],
  ["/failures", "Failures"],
  ["/prompt-lab", "Prompt Lab"],
  ["/changelog", "Changelog"],
  ["/badges", "Badges"],
  ["/arena", "Arena"],
  ["/methodology", "Methodology"],
] as const;

export default function App() {
  return (
    <>
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:rounded focus:bg-accent focus:px-3 focus:py-1 focus:text-accent-fg">
        Skip to content
      </a>
      <nav className="sticky top-0 z-10 border-b border-line bg-ink/90 backdrop-blur" aria-label="Main">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-5 py-3">
          <NavLink to="/" className="flex items-center gap-2 font-semibold">
            <span className="grid h-6 w-6 place-items-center rounded-md bg-accent"><span className="h-3 w-3 rounded-full border-2 border-accent-fg" /></span>
            AgentScope
          </NavLink>
          {links.map(([to, label]) => (
            <NavLink key={to} to={to} className={({ isActive }) => `text-sm ${isActive ? "text-fg" : "text-mute hover:text-fg"}`}>
              {label}
            </NavLink>
          ))}
          <a className="ml-auto text-sm text-mute hover:text-fg" href="https://github.com/maazkhan211/AgentScope">GitHub</a>
          <ThemeToggle />
        </div>
      </nav>
      <main id="main" className="mx-auto max-w-6xl px-5 py-10">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/findings" element={<Findings />} />
          <Route path="/leaderboard" element={<LeaderboardPage />} />
          <Route path="/run/:id" element={<RunPage />} />
          <Route path="/frontier" element={<Pareto />} />
          <Route path="/break" element={<BreakLab />} />
          <Route path="/portfolio" element={<Portfolio />} />
          <Route path="/failures" element={<Failures />} />
          <Route path="/prompt-lab" element={<PromptLab />} />
          <Route path="/changelog" element={<Changelog />} />
          <Route path="/badges" element={<Badges />} />
          <Route path="/arena" element={<Arena />} />
          <Route path="/methodology" element={<Methodology />} />
          <Route path="*" element={<p className="text-mute">Page not found.</p>} />
        </Routes>
      </main>
      <footer className="mx-auto max-w-6xl px-5 pb-10 text-sm text-mute">
        Free and open source. Synthetic datasets, small local models, small samples: read the methodology before quoting a number.
      </footer>
    </>
  );
}
