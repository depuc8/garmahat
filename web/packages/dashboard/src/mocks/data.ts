import type { SimPhone } from "@garmahat/shared";

// Fake range only: +91 00000 0xxxx
export const SIM_PHONES: SimPhone[] = [
  { id: "sim-riya", label: "Deepak", role: "reporter", number: "+91 00000 00001", language: "en" },
  { id: "sim-aman", label: "Aman", role: "volunteer", number: "+91 00000 00002", language: "en" },
  { id: "sim-neha", label: "Neha", role: "volunteer", number: "+91 00000 00003", language: "hi" },
  { id: "sim-kabir", label: "Kabir", role: "volunteer", number: "+91 00000 00004", language: "en" },
  { id: "sim-shelter", label: "Shelter caretaker", role: "shelter", number: "+91 00000 00005", language: "hi" },
  { id: "sim-spare", label: "Spare reporter", role: "reporter", number: "+91 00000 00006", language: "en" },
];
