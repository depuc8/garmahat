import { Navigate, Route, Routes } from "react-router-dom";
import { SimPage, SimPhonePage } from "./pages/Sim";

export function App() {
  return (
    <Routes>
      <Route path="/sim" element={<SimPage />} />
      <Route path="/sim/phone/:id" element={<SimPhonePage />} />
      <Route path="*" element={<Navigate to="/sim" replace />} />
    </Routes>
  );
}
