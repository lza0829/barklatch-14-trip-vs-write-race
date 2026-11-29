import React, { useEffect, useState } from "react";
import { api } from "../api";

const OUTCOMES = ["", "扳先拒写", "写成留缺口", "闩态拒写", "窗内拒写"];

export default function Contention() {
  const [rows, setRows] = useState([]);
  const [summary, setSummary] = useState(null);
  const [outcome, setOutcome] = useState("");
  const [err, setErr] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [list, sum] = await Promise.all([
        api.contention(undefined, outcome || undefined),
        api.contentionSummary(),
      ]);
      setRows(list);
      setSummary(sum);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [outcome]);

  return (
    <div className="page">
      <h1>争用桶</h1>
      <p className="sub">
        扳写争用裁决逐笔留痕。两臂结论靠 outcome 区分，双成记账须恒为 0；
        未入账缺口在漏喂台账可查，不收成忙线角标。
      </p>
      <div className="panel">
        <div className="row">
          <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
            {OUTCOMES.map((o) => (
              <option key={o} value={o}>
                {o || "全部 outcome"}
              </option>
            ))}
          </select>
          <button className="ghost" onClick={load}>
            刷新
          </button>
          {summary && (
            <span className="mono">
              汇总 {JSON.stringify(summary.by_outcome)} · 双成 {summary.double_booked_count}
            </span>
          )}
        </div>
        {err && <div className="err">{err}</div>}
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>板</th>
              <th>outcome</th>
              <th>闩事件</th>
              <th>写回执</th>
              <th>缺口台账</th>
              <th>详情</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.id}</td>
                <td className="mono">{r.board_id}</td>
                <td>
                  <span className={`tag ${r.outcome === "写成留缺口" ? "tripped" : "open"}`}>
                    {r.outcome}
                  </span>
                </td>
                <td className="mono">{r.latch_event_id ?? "-"}</td>
                <td className="mono">{r.write_attempt_id ?? "-"}</td>
                <td className="mono">{r.miss_id ?? "-"}</td>
                <td>{r.detail}</td>
                <td className="mono">{r.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
