// KI2 record glue for the pinned shogi-js-test parser.
// The pinned parser (796a2268) rejects header lines and resolves
// 右/左 disambiguation to the wrong piece, so a full historical
// record such as 1607-06-00-ohashi-honinbo.ki2 does not parse.
// This glue extracts the move tokens and resolves each against
// the library's own legal-move generation; rules adjudication
// stays in shogi-js-test. Replace with parseKi2GameBytes once a
// fixed library sha is pinned.
import {
  applyMove,
  initialPosition,
  legalMoves,
  parseKi2Game,
  squareIndex,
  type Game,
  type Move,
  type PieceKind,
  type Position,
  type Square,
} from "shogi-js-test";

// KI2 piece name to library kind, promoted forms included.
const PIECE_KIND: Record<string, PieceKind> = {
  歩: "P",
  香: "L",
  桂: "N",
  銀: "S",
  金: "G",
  角: "B",
  飛: "R",
  玉: "K",
  王: "K",
  と: "+P",
  成香: "+L",
  成桂: "+N",
  成銀: "+S",
  馬: "+B",
  龍: "+R",
  竜: "+R",
};

// Fullwidth file digit to file number.
const FILE_DIGIT: Record<string, number> = {
  "１": 1,
  "２": 2,
  "３": 3,
  "４": 4,
  "５": 5,
  "６": 6,
  "７": 7,
  "８": 8,
  "９": 9,
};

// Kanji rank to rank number.
const RANK_KANJI: Record<string, number> = {
  一: 1,
  二: 2,
  三: 3,
  四: 4,
  五: 5,
  六: 6,
  七: 7,
  八: 8,
  九: 9,
};

// One move token: side mark, destination, piece, suffixes.
const TOKEN =
  /^[▲△☗☖](同|[１-９][一二三四五六七八九])(成香|成桂|成銀|歩|香|桂|銀|金|角|飛|玉|王|と|馬|龍|竜)(.*)$/;

// Move tokens of a record, header and comment lines dropped.
// 「同　歩」 carries a fullwidth space inside one move; rejoin it.
function moveTokens(text: string): string[] {
  const tokens: string[] = [];
  for (const line of text.split(/\r?\n/)) {
    if (!/^[▲△☗☖]/.test(line)) continue;
    const parts = line
      .replace(/([▲△☗☖])/g, " $1")
      .split(/[\s　]+/)
      .filter(Boolean);
    for (let i = 0; i < parts.length; i++) {
      let token = parts[i] ?? "";
      if (/^[▲△☗☖]同$/.test(token) && i + 1 < parts.length) {
        token += parts[i + 1];
        i += 1;
      }
      tokens.push(token);
    }
  }
  return tokens;
}

// Keep only candidates passing a filter, unless it empties the set.
function narrow(candidates: Move[], keep: (move: Move) => boolean): Move[] {
  const kept = candidates.filter(keep);
  return kept.length > 0 ? kept : candidates;
}

// Resolve one token against legal moves of the position.
function resolveToken(pos: Position, token: string, prevTo: Square | null): Move {
  const match = TOKEN.exec(token);
  if (!match) throw new Error(`unrecognized KI2 move: ${token}`);
  const [, destination, pieceName, suffix] = match;
  const to: Square =
    destination === "同"
      ? (prevTo ??
        (() => {
          throw new Error(`同 with no previous move: ${token}`);
        })())
      : {
          file: FILE_DIGIT[destination?.[0] ?? ""] ?? 0,
          rank: RANK_KANJI[destination?.[1] ?? ""] ?? 0,
        };
  const kind = PIECE_KIND[pieceName ?? ""];
  const promote = (suffix ?? "").includes("成") && !(suffix ?? "").includes("不成");
  const drop = (suffix ?? "").includes("打");
  const legal = legalMoves(pos).filter(
    (move) => move.to.file === to.file && move.to.rank === to.rank,
  );
  const drops = legal.filter((move) => move.kind === "drop" && move.piece === kind);
  const boardMoves = legal.filter(
    (move) =>
      move.kind === "move" &&
      move.promote === promote &&
      pos.board[squareIndex(move.from)]?.kind === kind,
  );
  // 打 marks a drop; unmarked means the board piece when one can
  // move there, but some records drop unmarked when unambiguous.
  let candidates = drop ? drops : boardMoves.length > 0 ? boardMoves : drops;
  // Disambiguation suffixes, from the mover's point of view:
  // 右 is the smaller file for sente, the larger file for gote.
  const board = (move: Move): Square => (move.kind === "move" ? move.from : move.to);
  if ((suffix ?? "").includes("右") || (suffix ?? "").includes("左")) {
    const files = candidates.map((move) => board(move).file);
    const extreme =
      (suffix ?? "").includes("右") === (pos.turn === "sente")
        ? Math.min(...files)
        : Math.max(...files);
    candidates = narrow(candidates, (move) => board(move).file === extreme);
  }
  if ((suffix ?? "").includes("直")) {
    candidates = narrow(candidates, (move) => board(move).file === to.file);
  }
  if ((suffix ?? "").includes("上")) {
    candidates = narrow(candidates, (move) =>
      pos.turn === "sente" ? board(move).rank > to.rank : board(move).rank < to.rank,
    );
  }
  if ((suffix ?? "").includes("引")) {
    candidates = narrow(candidates, (move) =>
      pos.turn === "sente" ? board(move).rank < to.rank : board(move).rank > to.rank,
    );
  }
  if ((suffix ?? "").includes("寄")) {
    candidates = narrow(candidates, (move) => board(move).rank === to.rank);
  }
  if (candidates.length !== 1) {
    throw new Error(`KI2 move resolves to ${candidates.length} candidates: ${token}`);
  }
  return candidates[0] as Move;
}

// Decode record bytes: UTF-8 when valid, otherwise Shift_JIS.
// Records are being converted from Shift_JIS/CRLF to UTF-8/LF;
// both forms must read during and after the conversion.
export function decodeRecordBytes(bytes: Uint8Array): string {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("shift_jis").decode(bytes);
  }
}

// Parse a KI2 record from the standard initial position.
// Handicap starting positions are not handled by this glue.
export function parseKi2Record(text: string): Game {
  try {
    return parseKi2Game(text);
  } catch {
    // Fall through to token resolution against legal moves.
  }
  const initial = initialPosition();
  let pos = initial;
  let prevTo: Square | null = null;
  const moves: Move[] = [];
  for (const token of moveTokens(text)) {
    const move = resolveToken(pos, token, prevTo);
    moves.push(move);
    prevTo = move.to;
    pos = applyMove(pos, move);
  }
  if (moves.length === 0) throw new Error("no moves in KI2 record");
  return { initial, moves };
}
