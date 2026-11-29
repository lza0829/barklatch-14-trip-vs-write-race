import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Align() {
  const [data, setData] = useState(null);
  const [summary, setSummary] = useState(null);
  const [err, setErr] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [snap, sum] = await Promise.all([api.align(), api.contentionSummary()]);
      setData(snap);
      setSummary(sum);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  return (
    <div className="page">
      <h1>对读屏</h1>
      <p className="sub">
        板卡闩态、可写格、闩态戳、争用桶、复位窗、两类缺口、近节拍与近写口同屏互证。
        联调顺序：先争用桶与写回执，再闩态戳与可写格，最后核复位窗。
      </p>
      <div className="panel">
        <div className="row">
          <button className="ghost" onClick={load}>
            刷新对读
          </button>
          {summary && (
            <span className="mono">
              争用桶汇总 {JSON.stringify(summary.by_outcome)} · 双成记账 {summary.double_booked_count}
            </span>
          )}
        </div>
        {err && <div className="err">{err}</div>}
      </div>

      {data && (
        <>
          <div className="panel">
            <h3>可写格（旁读可重放）</h3>
            <table>
              <thead>
                <tr>
                  <th>板</th>
                  <th>策略</th>
                  <th>闩态</th>
                  <th>可写</th>
                  <th>裁决理由</th>
                  <th>闩态戳</th>
                  <th>缺口(写成未扳/漏喂)</th>
                </tr>
              </thead>
              <tbody>
                {data.可写格?.map((c) => (
                  <tr key={c.board_id}>
                    <td className="mono">#{c.board_id}</td>
                    <td>{c.policy_label}</td>
                    <td>
                      <span className={`tag ${c.latch_state === "开闩" ? "open" : "tripped"}`}>
                        {c.latch_state}
                      </span>
                    </td>
                    <td>
                      <span className={`tag ${c.writable ? "open" : "tripped"}`}>
                        {c.writable ? "可写" : "不可写"}
                      </span>
                    </td>
                    <td>{c.reason}</td>
                    <td>
                      <span className={`tag ${c.闩态戳?.stamped ? "open" : "tripped"}`}>
                        {c.闩态戳?.stamped ? "已亮" : "未亮"}
                      </span>
                      <span className="mono"> 事件#{c.闩态戳?.latch_event_id ?? "-"}</span>
                    </td>
                    <td className="mono">
                      {c.open_write_gap_count} / {c.open_feed_gap_count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <h3>板卡投影</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>名称</th>
                  <th>闩态</th>
                  <th>世代</th>
                  <th>最后喂狗</th>
                </tr>
              </thead>
              <tbody>
                {data.板卡投影?.map((b) => (
                  <tr key={b.id}>
                    <td className="mono">{b.id}</td>
                    <td>{b.name}</td>
                    <td>
                      <span className={`tag ${b.latch_state === "开闩" ? "open" : "tripped"}`}>
                        {b.latch_state}
                      </span>
                    </td>
                    <td className="mono">{b.feed_generation}</td>
                    <td className="mono">{b.last_feed_at}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <h3>争用桶近痕 · 双成记账 {summary?.double_booked_count ?? "-"}</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>板</th>
                  <th>裁决 outcome</th>
                  <th>闩事件</th>
                  <th>写回执</th>
                  <th>缺口</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {(data.争用桶近痕 || []).map((x) => (
                  <tr key={x.id}>
                    <td className="mono">{x.id}</td>
                    <td className="mono">{x.board_id}</td>
                    <td>
                      <span className={`tag ${x.outcome === "写成留缺口" ? "tripped" : "open"}`}>
                        {x.outcome}
                      </span>
                    </td>
                    <td className="mono">{x.latch_event_id ?? "-"}</td>
                    <td className="mono">{x.write_attempt_id ?? "-"}</td>
                    <td className="mono">{x.miss_id ?? "-"}</td>
                    <td>{x.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <h3>写成未扳未入账缺口 · {data.写成未扳缺口?.length || 0}</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>板</th>
                  <th>状态</th>
                  <th>挂账写ID</th>
                  <th>闩事件</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {(data.写成未扳缺口 || []).map((m) => (
                  <tr key={m.id}>
                    <td className="mono">{m.id}</td>
                    <td className="mono">{m.board_id}</td>
                    <td>
                      <span className="tag tripped">{m.status}</span>
                    </td>
                    <td className="mono">{m.write_ids || "-"}</td>
                    <td className="mono">{m.latch_event_id ?? "-"}</td>
                    <td>{m.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <h3>待补漏喂 · {data.待补漏喂?.length || 0}</h3>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>板</th>
                  <th>类型</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                {(data.待补漏喂 || []).map((m) => (
                  <tr key={m.id}>
                    <td className="mono">{m.id}</td>
                    <td className="mono">{m.board_id}</td>
                    <td>{m.kind}</td>
                    <td>{m.detail}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="panel">
            <h3>开窗投影 · {data.开窗投影?.length || 0}（未入账缺口未关前不得误开为可写）</h3>
            <pre className="mono" style={{ whiteSpace: "pre-wrap", color: "#cbb79a", margin: 0 }}>
              {JSON.stringify(data.开窗投影 || [], null, 2)}
            </pre>
          </div>
        </>
      )}
    </div>
  );
}
