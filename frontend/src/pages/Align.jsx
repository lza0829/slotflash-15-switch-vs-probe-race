import React, { useEffect, useState } from "react";
import { api } from "../api";

function lamp(role, color) {
  // 交错脏态在灯上直接标出：绿灯空闲、红灯现运行都不该出现。
  const dirty =
    (role === "空闲" && color === "绿") || (role === "现运行" && color === "红");
  const cls = dirty ? "warn" : role === "现运行" ? "run" : color === "绿" ? "ok" : color === "红" ? "bad" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {role}/{color}
      {dirty ? "（交错）" : ""}
    </span>
  );
}

function bootLamp(color, unred) {
  const cls = unred ? "warn" : color === "绿" ? "ok" : color === "红" ? "bad" : color === "黄" ? "run" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {color}
      {unred ? "（切成未红）" : ""}
    </span>
  );
}

export default function Align() {
  const [data, setData] = useState(null);
  const load = () => api.align().then(setData);
  useEffect(() => {
    load();
  }, []);
  if (!data) return <p className="muted">加载中…</p>;

  const slots = data.闪槽投影 || [];
  const boots = data.启动链投影 || [];
  const orders = data.写闪近单 || [];
  const policy = data.回退拨 || {};
  const buckets = data.切红碰撞桶 || [];
  const receipts = data.收口回执 || [];
  const gaps = data.切成未红缺口 || [];
  const replay = data.读侧重放 || [];

  return (
    <div className="stack">
      <section className="panel">
        <h1>校验屏</h1>
        <p className="muted">
          把闪槽角色、启动链色、两路回执、切红碰撞桶拉到同一屏对读。胜方一臂：{data.臂}。
        </p>
        <p className="mono">
          回退拨：{policy.mode || "—"} / {policy.hold_sec ?? "—"}s
        </p>
        <button className="btn" onClick={load}>
          刷新
        </button>
      </section>

      <section className="panel">
        <h2>闪槽投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>槽</th>
              <th>角色灯</th>
              <th>写态</th>
              <th>板现运行</th>
            </tr>
          </thead>
          <tbody>
            {slots.map((r) => (
              <tr key={`${r.board_id}-${r.slot_key}`}>
                <td>{r.board_name}</td>
                <td>{r.slot_key}</td>
                <td>{lamp(r.role, r.boot_color)}</td>
                <td>{r.write_state}</td>
                <td className="cyan">{r.active_slot}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>启动链投影</h2>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>启动色</th>
              <th>连败</th>
              <th>在途槽</th>
              <th>收口序号</th>
              <th>末笔</th>
              <th>切成未红</th>
            </tr>
          </thead>
          <tbody>
            {boots.map((r) => (
              <tr key={r.board_id}>
                <td>#{r.board_id}</td>
                <td>{bootLamp(r.color, r.切成未红)}</td>
                <td>{r.fail_streak}</td>
                <td>{r.pending_slot || "—"}</td>
                <td className="mono">{r.epoch}</td>
                <td className="mono">{r.last_actor}</td>
                <td>
                  {r.切成未红 ? (
                    <span className="coral mono">
                      未关 · 未降级 ×{r.缺口?.un_degraded_count ?? 1}
                    </span>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>切红碰撞桶</h2>
        <p className="muted">每次对撞只记一条；胜方恒为切槽，双成恒为 0。</p>
        <table className="table">
          <thead>
            <tr>
              <th>桶</th>
              <th>板</th>
              <th>胜</th>
              <th>负</th>
              <th>先到</th>
              <th>切槽回执</th>
              <th>打红回执</th>
              <th>双成</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            {buckets.length === 0 ? (
              <tr>
                <td colSpan={9} className="muted">
                  无对撞
                </td>
              </tr>
            ) : (
              buckets.map((b) => (
                <tr key={b.bucket_id}>
                  <td className="mono">#{b.bucket_id}</td>
                  <td>#{b.board_id}</td>
                  <td className="cyan">{b.winner}</td>
                  <td className="coral">{b.loser}</td>
                  <td>{b.first_seen}</td>
                  <td className="mono">{b.cut_receipt_id ?? "—"}</td>
                  <td className="mono">{b.red_receipt_id ?? "—"}</td>
                  <td className={b.double_success === 0 ? "cyan" : "coral"}>
                    {b.double_success}
                  </td>
                  <td className="muted">{b.detail}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>收口回执（两路互证）</h2>
        <table className="table">
          <thead>
            <tr>
              <th>#</th>
              <th>板</th>
              <th>回执</th>
              <th>结果</th>
              <th>初判</th>
              <th>目标槽</th>
              <th>角色</th>
              <th>灯色</th>
              <th>连败</th>
              <th>现运行</th>
              <th>桶</th>
            </tr>
          </thead>
          <tbody>
            {receipts.length === 0 ? (
              <tr>
                <td colSpan={11} className="muted">
                  暂无回执
                </td>
              </tr>
            ) : (
              receipts.map((x) => (
                <tr key={x.receipt_id}>
                  <td className="mono">{x.receipt_id}</td>
                  <td>#{x.board_id}</td>
                  <td>{x.回执}</td>
                  <td
                    className={
                      x.结果 === "挂缺口" ? "coral" : x.结果 === "落成" ? "cyan" : "muted"
                    }
                    title={x.detail}
                  >
                    {x.结果}
                  </td>
                  <td className="muted">{x.初判}</td>
                  <td>{x.target_slot || "—"}</td>
                  <td>{x.role_after || "—"}</td>
                  <td>{x.color_after || "—"}</td>
                  <td>{x.fail_streak_after ?? "—"}</td>
                  <td>{x.active_slot_after || "—"}</td>
                  <td className="mono">{x.clash_id ?? "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>切成未红缺口</h2>
        <table className="table">
          <thead>
            <tr>
              <th>#</th>
              <th>板</th>
              <th>状态</th>
              <th>未降级次数</th>
              <th>开时连败</th>
              <th>桶</th>
              <th>开</th>
              <th>关</th>
            </tr>
          </thead>
          <tbody>
            {gaps.length === 0 ? (
              <tr>
                <td colSpan={8} className="muted">
                  无缺口
                </td>
              </tr>
            ) : (
              gaps.map((g) => (
                <tr key={g.gap_id}>
                  <td className="mono">{g.gap_id}</td>
                  <td>#{g.board_id}</td>
                  <td className={g.status === "未关" ? "coral" : "muted"}>{g.status}</td>
                  <td>{g.un_degraded_count}</td>
                  <td>{g.fail_streak_at_open}</td>
                  <td className="mono">{g.clash_id}</td>
                  <td className="mono">{g.opened_at}</td>
                  <td className="mono">{g.closed_at || "—"}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>读侧重放</h2>
        <p className="muted">以最后一笔收口回执为准复算，最终角色与启动色须与左列投影一致。</p>
        <table className="table">
          <thead>
            <tr>
              <th>板卡</th>
              <th>板现运行</th>
              <th>回放现运行</th>
              <th>回放角色</th>
              <th>回放灯色</th>
              <th>回放连败</th>
              <th>依据回执</th>
            </tr>
          </thead>
          <tbody>
            {replay.map((r) => (
              <tr key={r.board_id}>
                <td>{r.board_name}</td>
                <td className="cyan">{r.active_slot_now}</td>
                <td>{r.replay_active_slot}</td>
                <td>{r.replay_role}</td>
                <td>{r.replay_color || "—"}</td>
                <td>{r.replay_fail_streak ?? "—"}</td>
                <td className="mono">{r.from_receipt ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>写闪近单</h2>
        <table className="table">
          <thead>
            <tr>
              <th>ID</th>
              <th>板卡</th>
              <th>目标槽</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            {orders.length === 0 ? (
              <tr>
                <td colSpan={4} className="muted">
                  暂无近单
                </td>
              </tr>
            ) : (
              orders.map((r) => (
                <tr key={r.id}>
                  <td>{r.id}</td>
                  <td>#{r.board_id}</td>
                  <td>{r.target_slot}</td>
                  <td>{r.status}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </section>
    </div>
  );
}
