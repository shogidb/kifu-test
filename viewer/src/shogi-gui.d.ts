// Types for the pinned shogi-gui-test source entry.
// The package ships TypeScript source; Vite transpiles it at build
// time, and this declaration keeps the viewer's typecheck local.
import type { ComponentType } from "react";
import type { Game as LibGame } from "shogi-js-test";

// Opaque GUI game state produced by loadRecord.
export interface Game {
  readonly cursor: number;
  readonly played: readonly unknown[];
}

// Board and replay component; remount with a new key per record.
export declare const App: ComponentType<{ initialGame?: Game }>;

// Load a parsed library record as a replayable game at move 0.
export declare function loadRecord(record: LibGame): Game;
