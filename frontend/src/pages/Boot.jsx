import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api";

function colorLamp(color, unred) {
  const cls = unred ? "warn" : color === "绿" ? "ok" : color === "红" ? "bad" : color === "黄" ? "run" : "";
  return (
    <span className={`slot-lamp ${cls}`}>
      <i />
      {color}
      {unred ? "（切成未红）" : ""}
    </span>
  );
}

function receiptText(r) {
  if (!r) return <span className="muted">—</span>;
  if (r.结果 === "挂缺口") {
    return (
      <span className="coral" title={r.detail}>
        {r.回执}：挂缺口（初判{r.初判}）
      </span>
    );
  }
  const cls = r.结果 === "落成" ? "cyan" : "coral";
  return (
    <span className={cls} title={r.detail}>
      {r.回执}：{r.结果}
      {r.target_slot ? ` ${r.target_slot}` : ""}
    </span>
  );
}

export default function Boot() {
  const [rows, setRows] = useState([]);
  const [receipts, setReceipts] = useState({});
  const [note, setNote] = useState("");

  const load = useCallback(() => {
    return api.boot().then((list) => {
      setRows(list);
      return Promise.all(
        list.map((r) =>
          api.receipts(r.board_id, 5).then((rs) => [r.board_id, rs])
        )
      ).then((pairs) => setReceipts(Object.fromEntries(pairs)));
    });
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const act = (p) => p.then(load);

  return (
    <section className="panel">
      <h1>启动链</h1>
      <p className="muted">
        切槽压住打红：切槽落成时打红只挂「切成未红」缺口，不降空闲、不涨连败；角色灯与启动色同笔落定。
      </p>
      {rows.some((r) => r.切成未红) && (
        <p className="coral mono">
          存在未关缺口：启动色未红，缺口可核；关闭缺口不清连败。
        </p>
      )}
      <table className="table">
        <thead>
          <tr>
            <th>板卡</th>
            <th>现运行</th>
            <th>在途槽</th>
            <th>启动色</th>
            <th>连败</th>
            <th>切成未红 / 缺口</th>
            <th>最近回执</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.board_id}>
              <td>{r.board_name}</td>
              <td className="cyan">{r.active_slot}</td>
              <td>{r.pending_slot || "—"}</td>
              <td>{colorLamp(r.color, r.切成未红)}</td>
              <td>{r.fail_streak}</td>
              <td>
                {r.切成未红 ? (
                  <span className="coral mono">
                    切成未红 · 未降级 ×{r.缺口?.un_degraded_count ?? 1}
                  </span>
                ) : r.缺口 ? (
                  <span className="muted mono">缺口已关</span>
                ) : (
                  <span className="muted">—</span>
                )}
              </td>
              <td>
                {(receipts[r.board_id] || []).slice(0, 2).map((x) => (
                  <div key={x.receipt_id} className="mono">
                    #{x.receipt_id} {receiptText(x)}
                  </div>
                ))}
                {!(receipts[r.board_id] || []).length && (
                  <span className="muted">—</span>
                )}
              </td>
              <td>
                <div className="row">
                  <button
                    className="btn"
                    onClick={() =>
                      act(
                        api.switchSlot({
                          board_id: r.board_id,
                          target_slot: "A",
                          base_epoch: r.epoch,
                        })
                      )
                    }
                  >
                    切 A
                  </button>
                  <button
                    className="btn"
                    onClick={() =>
                      act(
                        api.switchSlot({
                          board_id: r.board_id,
                          target_slot: "B",
                          base_epoch: r.epoch,
                        })
                      )
                    }
                  >
                    切 B
                  </button>
                  <button
                    className="btn danger"
                    onClick={() =>
                      act(
                        api.setBootColor(r.board_id, {
                          color: "红",
                          base_epoch: r.epoch,
                        })
                      )
                    }
                  >
                    打红
                  </button>
                  {r.缺口未关 && (
                    <button
                      className="btn"
                      onClick={() => act(api.closeGap(r.board_id, note || "人工确认关闭"))}
                    >
                      关缺口
                    </button>
                  )}
                  <button className="btn" onClick={() => act(api.rollbackHalf(r.board_id))}>
                    回滚半截
                  </button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row">
        <input
          placeholder="缺口关闭备注"
          value={note}
          onChange={(e) => setNote(e.target.value)}
        />
        <button className="btn" onClick={load}>
          刷新
        </button>
      </div>
    </section>
  );
}
