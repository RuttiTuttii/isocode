# AgentGit Harness — desktop UI

Tauri 2 + Svelte 5 + TypeScript shell. Screen 1 is the phase 0 setup wizard.

## prerequisites

- node 20+, npm 9+
- rust toolchain (cargo) only for `tauri` commands; web dev and `build` work without it

## run dev mode

```sh
cd ui
npm install
npm run dev      # opens http://localhost:1420, mock data on by default
```

mock mode serves fixtures from `src/mocks/` and needs no backend.
to try the live sidecar, start with `VITE_MOCK=0 npm run dev`
(the `harness` binary must be on PATH; failures fall back to mocks).

## other commands

```sh
npm run check    # svelte-check + tsc strict
npm run build    # typecheck then vite production bundle into dist/
npx tauri dev    # full desktop shell (needs cargo + harness sidecar)
npx tauri build  # desktop installer (needs cargo + harness sidecar)
```

## layout

- `src/lib/api.ts` — spawns `harness ... --json`, parses the single stdout
  object per `docs/API_CONTRACT.md`; mock toggle included
- `src/lib/types.ts` — contract v1 shapes (`doctor`, `init`, failure envelope)
- `src/components/SetupWizard.svelte` — screen 1 (phase 0)
- `src/components/ProviderList.svelte` — provider rows with alive status + key fields
- `src/mocks/` — `doctor.json`, `init.json` fixtures matching the contract exactly
- `src-tauri/` — Tauri 2 shell stub (config, capabilities, minimal `main.rs`)
