import { Navigate, Route, Routes } from "react-router-dom";
import { RequireStaff } from "./components/SignIn";
import { Layout } from "./components/Layout";
import { CaseDetailPage } from "./pages/CaseDetail";
import { OperationsPage } from "./pages/Operations";
import { SimPage, SimPhonePage } from "./pages/Sim";

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<RequireStaff><OperationsPage /></RequireStaff>} />
        <Route path="/cases/:id" element={<RequireStaff><CaseDetailPage /></RequireStaff>} />
      </Route>
      <Route path="/sim" element={<RequireStaff>{(s) => <SimPage session={s} />}</RequireStaff>} />
      <Route path="/sim/phone/:id" element={<RequireStaff><SimPhonePage /></RequireStaff>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
