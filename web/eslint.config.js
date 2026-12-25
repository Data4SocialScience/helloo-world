// @ts-check
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";

export default defineConfig(
  {
    // contract.generated.ts is written by `npm run api-types`, never by hand.
    ignores: [
      "dist/",
      "node_modules/",
      "coverage/",
      "test-results/",
      "src/api/contract.generated.ts",
    ],
  },
  tseslint.configs.strictTypeChecked,
  {
    languageOptions: {
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
  reactHooks.configs.flat.recommended,
  {
    // This file is plain JavaScript outside tsconfig.json; lint it without types.
    files: ["eslint.config.js"],
    extends: [tseslint.configs.disableTypeChecked],
  },
);
