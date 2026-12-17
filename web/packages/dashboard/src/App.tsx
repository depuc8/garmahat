import { Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { CaseDetailPage } from "./pages/CaseDetail";
import { OperationsPage } from "./pages/Operations";
import { SimPage, SimPhonePage } from "./pages/Sim";

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<OperationsPage />} />
        <Route path="/cases/:id" element={<CaseDetailPage />} />
        <Route path="/sim" element={<SimPage />} />
      </Route>
      <Route path="/sim/phone/:id" element={<SimPhonePage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
