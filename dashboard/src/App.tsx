import { Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { SignIn } from "./pages/SignIn";
import { RequireHandler } from "./session";

export function App() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignIn />} />
      <Route element={<RequireHandler />}>
        <Route element={<Layout />}>
          <Route index element={<p>Queue</p>} />
        </Route>
      </Route>
    </Routes>
  );
}
