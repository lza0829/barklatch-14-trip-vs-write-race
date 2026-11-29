import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function Miss() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      setRows(await api.miss());
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  const close = async (id) => {
    setErr("");
    setMsg("");
    try {
      await api.closeMiss({ ledger_id: id, note: "已补" });
      setMsg(`台账#${id} 已关闭`);
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  return (
    <div className="page">
      <h1>漏喂台账</h1>
      <p className="sub">
        分两类：漏喂缺口与「写成未扳」未入账缺口。后者未关闭前闩态戳不补亮、恢复被挡；
        未入账缺口不收成忙线角标，逐笔可查。
      </p>
      <div className="panel">
        <div className="row">
          <button className="ghost" onClick={load}>
            刷新
          </button>
        </div>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>板</th>
              <th>类型</th>
              <th>状态</th>
              <th>挂账写</th>
              <th>详情</th>
              <th>开立</th>
              <th>关闭</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="mono">{r.id}</td>
                <td className="mono">{r.board_id}</td>
                <td>
                  <span className={`tag ${r.kind === "写成未扳" ? "tripped" : "open"}`}>
                    {r.kind || "漏喂"}
                  </span>
                </td>
                <td>
                  <span className={`tag ${r.status === "待补" ? "tripped" : "open"}`}>{r.status}</span>
                </td>
                <td className="mono">{r.write_ids || "-"}</td>
                <td>{r.detail}</td>
                <td className="mono">{r.opened_at}</td>
                <td className="mono">{r.closed_at || "-"}</td>
                <td>
                  {r.status === "待补" && (
                    <button className="ghost" onClick={() => close(r.id)}>
                      关闭
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
