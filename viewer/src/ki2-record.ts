// KI2 record loading for the viewer.
// Parsing is shogi-js-test parseKi2Game directly; the pinned
// library reads full historical records, headers and handicaps
// included, so no token-resolution glue remains here.
import { parseKi2Game, type Game } from "shogi-js-test";

// Decode record bytes: stored records are UTF-8 with LF endings.
export function decodeRecordBytes(bytes: Uint8Array): string {
  return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
}

// Parse a KI2 record; a record with no moves is an error here
// even though the library returns an empty game for it.
export function parseKi2Record(text: string): Game {
  const game = parseKi2Game(text);
  if (game.moves.length === 0) throw new Error("no moves in KI2 record");
  return game;
}
