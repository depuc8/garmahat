import js from "@eslint/js";
import ts from "typescript-eslint";

export default [
  { ignores: ["cdk.out/**"] },
  js.configs.recommended,
  ...ts.configs.recommended,
];
