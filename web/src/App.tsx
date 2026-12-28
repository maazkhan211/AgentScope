import { Route, Routes } from "react-router-dom";
import { Nav } from "./components/Nav";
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

export default function App() {
  return (
    <>
      <a
        href="#main"
        onClick={(e) => {
          // The site uses hash routing, so a plain #main link would navigate to a page called "main".
          e.preventDefault();
          const m = document.getElementById("main");
          m?.focus();
          m?.scrollIntoView();
        }}
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:rounded focus:bg-accent focus:px-3 focus:py-1 focus:text-accent-fg">
        Skip to content
      </a>
      <Nav />
      <main id="main" tabIndex={-1} className="mx-auto max-w-6xl px-5 py-10 focus:outline-none">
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
