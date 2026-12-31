// Kifu viewer: period index and KI2 records served same-origin
// from this repository's Pages site, parsed by shogi-js-test and
// replayed on the shogi-gui-test board component.
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { App, loadRecord, type Game } from "shogi-gui-test/src/index";
import { decodeRecordBytes, parseKi2Record } from "./ki2-record";

// Period directories of the KI2 collection, in order.
const PERIODS = ["1600", "1650", "1700", "1750", "1800", "1850", "1900", "1910", "1920"];

// Record shown on first load: the oldest surviving game.
const DEFAULT_PERIOD = "1600";
const DEFAULT_FILE = "1607-06-00-ohashi-honinbo.ki2";

// One index entry of a period directory.
interface IndexEntry {
  file: string;
  date: string;
  sente: string;
  gote: string;
}

// Period and file from the URL query, defaults applied.
function initialSelection(): { period: string; file: string } {
  const params = new URLSearchParams(window.location.search);
  const period = params.get("period") ?? DEFAULT_PERIOD;
  return {
    period: PERIODS.includes(period) ? period : DEFAULT_PERIOD,
    file: params.get("file") ?? DEFAULT_FILE,
  };
}

// Viewer root: selectors above the embedded board.
function Viewer(): React.JSX.Element {
  const [selection, setSelection] = useState(initialSelection);
  const [entries, setEntries] = useState<IndexEntry[]>([]);
  const [game, setGame] = useState<Game | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Load the period index whenever the period changes.
  useEffect(() => {
    let cancelled = false;
    fetch(`data/ki2/${selection.period}/index.json`)
      .then((response) => {
        if (!response.ok) throw new Error(`index fetch failed: ${response.status}`);
        return response.json() as Promise<{ games: IndexEntry[] }>;
      })
      .then((index) => {
        if (!cancelled) setEntries(index.games);
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => {
      cancelled = true;
    };
  }, [selection.period]);

  // Load and parse the selected record, same-origin.
  useEffect(() => {
    let cancelled = false;
    setGame(null);
    setError(null);
    fetch(`data/ki2/${selection.period}/${selection.file}`)
      .then((response) => {
        if (!response.ok) throw new Error(`record fetch failed: ${response.status}`);
        return response.arrayBuffer();
      })
      .then((bytes) => {
        if (cancelled) return;
        const text = decodeRecordBytes(new Uint8Array(bytes));
        setGame(loadRecord(parseKi2Record(text)));
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => {
      cancelled = true;
    };
  }, [selection]);

  // Keep the URL shareable for the selected record.
  const select = (period: string, file: string): void => {
    setSelection({ period, file });
    const url = new URL(window.location.href);
    url.searchParams.set("period", period);
    url.searchParams.set("file", file);
    window.history.replaceState(null, "", url);
  };

  return (
    // Centered app column, same width as the embedded board.
    <div
      style={{
        fontFamily: "sans-serif",
        width: "min(92vw, 540px)",
        margin: "0 auto",
        padding: "16px 0",
        textAlign: "center",
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
      }}
    >
      <h1 style={{ margin: "0 0 12px" }}>Kifu viewer</h1>
      <div
        style={{
          display: "flex",
          gap: 8,
          flexWrap: "wrap",
          justifyContent: "center",
          marginBottom: 8,
          width: "100%",
        }}
      >
        <select
          aria-label="Period"
          value={selection.period}
          onChange={(event) => {
            const period = event.target.value;
            select(period, period === DEFAULT_PERIOD ? DEFAULT_FILE : "");
          }}
        >
          {PERIODS.map((period) => (
            <option key={period} value={period}>
              {period}
            </option>
          ))}
        </select>
        <select
          aria-label="Game"
          value={selection.file}
          onChange={(event) => select(selection.period, event.target.value)}
          style={{ maxWidth: "100%" }}
        >
          {entries.map((entry) => (
            <option key={entry.file} value={entry.file}>
              {entry.date} {entry.sente} - {entry.gote}
            </option>
          ))}
        </select>
      </div>
      <p>
        {selection.period}/{selection.file}
      </p>
      {error ? <p style={{ color: "#b71c1c" }}>{error}</p> : null}
      {!game && !error ? <p>Loading...</p> : null}
      {game ? <App key={`${selection.period}/${selection.file}`} initialGame={game} /> : null}
    </div>
  );
}

// Mount the viewer.
const root = document.getElementById("root");
if (!root) throw new Error("missing #root element");
createRoot(root).render(<Viewer />);
