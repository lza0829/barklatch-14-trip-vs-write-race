import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Writes() {
  const [boards, setBoards] = useState([]);
  const [rows, setRows] = useState([]);
  const [cell, setCell] = useState(null);
  const [boardId, setBoardId] = useState(1);
  const [payload, setPayload] = useState("cfg=1");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [bs, ws, c] = await Promise.all([
        api.boards(),
        api.writes(),
        api.writableCell(Number(boardId)),
      ]);
      setBoards(bs);
      setRows(ws);
      setCell(c);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [boardId]);

  const tryWrite = async () => {
    setErr("");
    setMsg("");
    try {
      await api.tryWrite({ board_id: Number(boardId), payload });
      setMsg("写成");
      await load();
    } catch (e) {
      setErr(String(e.message || e));
      await load();
    }
  };

  return (
    <div className="page">
      <h1>业务写口</h1>
      <p className="sub">试探板侧业务写。扳进途中/复位窗/已扳闩按策略裁决并留争用痕。</p>
      <div className="panel">
        <div className="row">
          <select value={boardId} onChange={(e) => setBoardId(Number(e.target.value))}>
            {boards.map((b) => (
              <option key={b.id} value={b.id}>
                #{b.id} {b.name}
              </option>
            ))}
          </select>
          <input value={payload} onChange={(e) => setPayload(e.target.value)} style={{ minWidth: 180 }} />
          <button onClick={tryWrite}>试写</button>
          <button className="ghost" onClick={load}>
            刷新
          </button>
        </div>
        {cell && (
          <div className="row" style={{ marginTop: 8 }}>
            <span className={`tag ${cell.writable ? "open" : "tripped"}`}>
              可写格：{cell.writable ? "可写" : "不可写"}
            </span>
            <span className="mono">{cell.policy_label}</span>
            <span className="mono">理由：{cell.reason}</span>
            <span className={`tag ${cell.闩态戳?.stamped ? "open" : "tripped"}`}>
              闩态戳：{cell.闩态戳?.stamped ? "已亮" : "未亮"}
            </span>
            <span className="mono">写成未扳缺口：{cell.open_write_gap_count}</span>
          </div>
        )}
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </div>
      <div className="panel">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>板</th>
              <th>载荷</th>
              <th>结果</th>
              <th>争用裁决</th>
              <th>备注</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.id}</td>
                <td className="mono">{r.board_id}</td>
                <td className="mono">{r.payload}</td>
                <td>
                  <span className={`tag ${r.result === "写成" ? "open" : "tripped"}`}>{r.result}</span>
                </td>
                <td>{r.contention_outcome || "-"}</td>
                <td>{r.note}</td>
                <td className="mono">{r.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
