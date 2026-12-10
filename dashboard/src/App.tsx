import { Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { Evaluation } from "./pages/Evaluation";
import { LatestDispatch } from "./pages/LatestDispatch";
import { Queue } from "./pages/Queue";
import { Scoreboard } from "./pages/Scoreboard";
import { SignIn } from "./pages/SignIn";
import { RequireHandler } from "./session";

export function App() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignIn />} />
      <Route element={<RequireHandler />}>
        <Route element={<Layout />}>
          <Route index element={<Queue />} />
          <Route path="dispatch" element={<LatestDispatch />} />
          <Route path="scoreboard" element={<Scoreboard />} />
          <Route path="evaluations/:id" element={<Evaluation />} />
        </Route>
      </Route>
    </Routes>
  );
}
