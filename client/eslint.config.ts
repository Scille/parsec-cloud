// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { fixupPluginRules } from '@eslint/compat';
import noRelativeImportPaths from 'eslint-plugin-no-relative-import-paths';
import pluginVue from 'eslint-plugin-vue';
import { defineConfig } from 'eslint/config';
import globals from 'globals';
import tseslint from 'typescript-eslint';
import vueParser from 'vue-eslint-parser';

export default defineConfig([
  ...pluginVue.configs['flat/recommended'],
  {
    ignores: [
      'pkg/**',
      'dist/**',
      'node_modules/**',
      'electron/build/**',
      'electron/app/**',
      'electron/app-editics/**',
      'electron/src/**',
      'electron/dist/**',
      'electron/live-runner.js',
      'electron/node_modules/**',
      'public/vendor/**',
      'test-results/**',
      'src/views/testing/**',
      'bindings/**',
      'playwright.config.ts',
      'merge-playwright.ts',
      'src/parsec/mock_files/**',
      'src/vite-env.d.ts',
      'playwright-report/**',
    ],
  },
  {
    files: ['**/*.ts'],
    languageOptions: {
      parser: tseslint.parser,
      parserOptions: {
        ecmaVersion: 'latest',
        sourceType: 'module',
      },
      globals: {
        ...globals.browser,
        ...globals.node,
      },
    },
    plugins: {
      '@typescript-eslint': tseslint.plugin,
      // Using fixupPluginRules wrapper because the 'eslint-plugin-no-relative-import-paths' plugin v1.6.1
      // is not compatible with ESLint v10.
      // Remove the wrapper once this is fixed:
      // https://github.com/MelvinVermeer/eslint-plugin-no-relative-import-paths/issues/48
      // https://github.com/MelvinVermeer/eslint-plugin-no-relative-import-paths/pull/47
      'no-relative-import-paths': fixupPluginRules(noRelativeImportPaths),
    },
  },
  {
    files: ['**/*.vue'],
    languageOptions: {
      parser: vueParser,
      parserOptions: {
        parser: tseslint.parser,
        ecmaVersion: 'latest',
        sourceType: 'module',
      },
      globals: {
        ...globals.browser,
        ...globals.node,
      },
    },
  },
  {
    plugins: {
      '@typescript-eslint': tseslint.plugin,
      // Using fixupPluginRules wrapper because the 'eslint-plugin-no-relative-import-paths' plugin v1.6.1
      // is not compatible with ESLint v10.
      // Remove the wrapper once this is fixed:
      // https://github.com/MelvinVermeer/eslint-plugin-no-relative-import-paths/issues/48
      // https://github.com/MelvinVermeer/eslint-plugin-no-relative-import-paths/pull/47
      'no-relative-import-paths': fixupPluginRules(noRelativeImportPaths),
    },
  },
  {
    rules: {
      'no-console': process.env.NODE_ENV === 'production' ? 'warn' : 'off',
      'no-debugger': process.env.NODE_ENV === 'production' ? 'warn' : 'off',
      'no-var': 'error',
      semi: 'error',
      'no-useless-return': 'error',
      'no-trailing-spaces': 'error',
      'no-multiple-empty-lines': ['error', { max: 1, maxEOF: 0 }],
      'prefer-const': 'error',
      'comma-dangle': [
        'error',
        {
          arrays: 'always-multiline',
          objects: 'always-multiline',
          imports: 'always-multiline',
          exports: 'always-multiline',
          functions: 'always-multiline',
        },
      ],
      indent: ['error', 2, { SwitchCase: 1, offsetTernaryExpressions: true }],
      camelcase: 'error',
      'max-len': ['error', 140],
      quotes: ['error', 'single', { avoidEscape: true }],
      eqeqeq: 'error',
      'dot-notation': 'error',
      'no-alert': 'error',
      'comma-spacing': 'error',
      'no-unused-vars': 'off',
      '@typescript-eslint/no-unused-vars': [
        'warn',
        {
          args: 'all',
          argsIgnorePattern: '^_',
          caughtErrors: 'all',
          caughtErrorsIgnorePattern: '^_',
          destructuredArrayIgnorePattern: '^_',
          varsIgnorePattern: '^_',
          ignoreRestSiblings: true,
        },
      ],
      'eol-last': 'error',
      'no-useless-concat': 'error',
      'prefer-template': 'error',
      'spaced-comment': [
        'error',
        'always',
        {
          block: { balanced: true },
        },
      ],
      'array-bracket-spacing': 'error',
      'arrow-parens': 'error',
      'arrow-spacing': 'error',
      'block-spacing': 'error',
      'brace-style': 'error',
      '@typescript-eslint/explicit-function-return-type': 'off',
      '@typescript-eslint/no-explicit-any': 'off',
      'vue/html-indent': ['error', 2],
      'vue/no-deprecated-slot-attribute': 'off',
      'vue/component-name-in-template-casing': [
        'error',
        'kebab-case',
        {
          registeredComponentsOnly: false,
        },
      ],
      'vue/block-tag-newline': [
        'error',
        {
          singleline: 'always',
          multiline: 'always',
          maxEmptyLines: 0,
        },
      ],
      'vue/attributes-order': 'off',
      'vue/padding-line-between-blocks': 'error',
      'vue/no-spaces-around-equal-signs-in-attribute': 'error',
      'vue/html-self-closing': [
        'error',
        {
          html: {
            void: 'always',
            normal: 'always',
            component: 'always',
          },
        },
      ],
      'vue/singleline-html-element-content-newline': 'off',
      'vue/no-props-shadow': 'error',
    },
  },
  {
    // typescript-eslint rules rely on its own parser; plain JS files use espree.
    files: ['**/*.{js,cjs,mjs}'],
    rules: {
      '@typescript-eslint/no-unused-vars': 'off',
      'no-unused-vars': ['warn', { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_' }],
    },
  },
  {
    files: ['src/**'],
    rules: {
      'no-relative-import-paths/no-relative-import-paths': [
        'error',
        {
          allowSameFolder: false,
          prefix: '@',
        },
      ],
    },
  },
  {
    // Editics host page is not part of the app's import graph since it is loaded in an iframe.
    files: ['editics/**'],
    rules: {
      'no-relative-import-paths/no-relative-import-paths': 'off',
    },
  },
]);
