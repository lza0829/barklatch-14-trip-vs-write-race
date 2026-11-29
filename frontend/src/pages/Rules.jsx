import React, { useEffect, useState } from "react";
import { api } from "../api";

const POLICIES = [
  { value: "trip_first", label: "trip_first · 扳闩推进优先否决开写（默认）" },
  { value: "write_first", label: "write_first · 开写落地留写成未扳缺口" },
];

export default function Rules() {
  const [rows, setRows] = useState([]);
  const [events, setEvents] = useState([]);
  const [key, setKey] = useState("reset_window_sec");
  const [value, setValue] = useState("20");
  const [policy, setPolicy] = useState("trip_first");
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [s, ev] = await Promise.all([api.settings(), api.events()]);
      setRows(s);
      setEvents(ev);
      const p = s.find((r) => r.key === "contention_policy");
      if (p) setPolicy(p.value);
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  useEffect(() => {
    load();
  }, []);

  const save = async () => {
    setErr("");
    setMsg("");
    try {
      await api.setSetting({ key, value });
      setMsg("板规已写");
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  const savePolicy = async () => {
    setErr("");
    setMsg("");
    try {
      await api.setSetting({ key: "contention_policy", value: policy });
      setMsg(`争用策略已写：${policy}`);
      await load();
    } catch (e) {
      setErr(String(e.message || e));
    }
  };

  return (
    <div className="page">
      <h1>板规</h1>
      <p className="sub">
        默认超时、复位窗长、漏喂自动开立，以及扳写争用裁决策略。策略在板规层定死，
        推进路径上不再弹选型。
      </p>

      <div className="panel">
        <h3>扳写争用策略（二择一贯到底）</h3>
        <div className="row">
          <select value={policy} onChange={(e) => setPolicy(e.target.value)}>
            {POLICIES.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
          <button onClick={savePolicy}>保存策略</button>
          <button className="ghost" onClick={load}>
            刷新
          </button>
        </div>
        <p className="sub" style={{ marginTop: 8 }}>
          trip_first：扳成则业务写整笔失败，写态不落成写成，争用桶不记双成。
          write_first：闩开期间写落成，扳闩挂写成未扳未入账缺口，缺口关闭前闩态戳不补亮、恢复被挡。
        </p>
        {err && <div className="err">{err}</div>}
        {msg && <div className="ok">{msg}</div>}
      </div>

      <div className="panel">
        <h3>其他板规</h3>
        <div className="row">
          <input value={key} onChange={(e) => setKey(e.target.value)} />
          <input value={value} onChange={(e) => setValue(e.target.value)} />
          <button onClick={save}>写入</button>
        </div>
        <table>
          <thead>
            <tr>
              <th>键</th>
              <th>值</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.key}>
                <td className="mono">{r.key}</td>
                <td className="mono">{r.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h3>事件旁读</h3>
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>类型</th>
              <th>详情</th>
              <th>时间</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e) => (
              <tr key={e.id}>
                <td className="mono">{e.id}</td>
                <td>{e.kind}</td>
                <td>{e.detail}</td>
                <td className="mono">{e.at}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
