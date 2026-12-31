// Formal tests for the KI2 glue against the committed records.
// Expectations come from the record itself: its ending line states
// the move count, and every resolved move must be legal.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { applyMove } from "shogi-js-test";
import { decodeRecordBytes, parseKi2Record } from "../src/ki2-glue";

// Read one committed record, UTF-8 or Shift_JIS as stored.
function recordText(period: string, file: string): string {
  const bytes = readFileSync(new URL(`../../data/ki2/${period}/${file}`, import.meta.url));
  return decodeRecordBytes(bytes);
}

describe("parseKi2Record", () => {
  it("replays the oldest record, 1607-06-00-ohashi-honinbo.ki2", () => {
    const text = recordText("1600", "1607-06-00-ohashi-honinbo.ki2");
    // The ending line of the record states 133 moves.
    expect(text).toContain("まで133手で");
    const game = parseKi2Record(text);
    expect(game.moves).toHaveLength(133);
    // First move ▲７六歩, last move ▲６三香成.
    expect(game.moves[0]?.to).toEqual({ file: 7, rank: 6 });
    expect(game.moves[132]?.to).toEqual({ file: 6, rank: 3 });
    // Every move applies legally in sequence.
    let pos = game.initial;
    for (const move of game.moves) pos = applyMove(pos, move);
    expect(pos.turn).toBe("gote");
  });

  it("rejects text with no moves", () => {
    expect(() => parseKi2Record("開始日時：1607/06/00\n")).toThrow();
  });
});
