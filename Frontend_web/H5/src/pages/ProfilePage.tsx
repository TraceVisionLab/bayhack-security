import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { ChevronRight, Database, MessageSquareText, Search, ServerCog, Settings2, ShieldCheck } from "lucide-react";
import {
  getServiceConfig, getUser, listReviews, saveServiceConfig, type ServiceMode,
} from "../api/client";
import type { Review } from "../api/types";
import { BrandMark, BRAND_SLOGAN, BRAND_TAGLINE } from "../components/BrandMark";
import { BottomNav, EmptyState, ErrorState, IconButton, Sheet, Spinner, Tag } from "../components/ui";
import { DECISION_LABEL, timeLabel } from "../format";
import { useLoad } from "../hooks";
import { useStation } from "../station";

export const DECISION_TONE = { confirmed: "green", dismissed: "gray", uncertain: "amber" } as const;

export function matchReview(review: Review, keyword: string): boolean {
  const key = keyword.trim().toLowerCase();
  if (!key) return true;
  return [review.event_id, review.note ?? "", timeLabel(review.created_at), review.created_at]
    .some((value) => value.toLowerCase().includes(key));
}

export default function ProfilePage() {
  const navigate = useNavigate();
  const { user, mode } = useStation();
  const reviews = useLoad((signal) => listReviews(signal), [mode]);
  const [keyword, setKeyword] = useState("");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [selected, setSelected] = useState<Review | null>(null);
  const name = useMemo(
    () => user.data?.display_name?.trim() || user.data?.user_id,
    [user.data],
  );
  const items = (reviews.data ?? []).filter((r) => matchReview(r, keyword))
    .sort((a, b) => b.created_at.localeCompare(a.created_at));

  return (
    <div className="page">
      <div className="ambient" aria-hidden />
      <header className="profile-header">
        <BrandMark size={48} />
        <div className="profile-header__text">
          <h1>ParTrace Vision</h1>
          <p>
            {user.error ? "用户信息读取失败" : name ?? "正在读取用户…"}
            {user.data?.role ? ` · ${user.data.role}` : ""}
          </p>
        </div>
        <Tag tone={mode === "mock" ? "amber" : "green"}>{mode === "mock" ? "演示数据" : "已连接后端"}</Tag>
        <IconButton label="设置" className="glass-btn" onClick={() => setSettingsOpen(true)}>
          <Settings2 size={20} />
        </IconButton>
      </header>

      <main className="page__content">
        <label className="search-box">
          <Search size={17} aria-hidden />
          <input type="search" value={keyword} onChange={(e) => setKeyword(e.target.value)}
            placeholder="搜索事件编号、备注或时间" aria-label="搜索审核记录" />
        </label>

        <div className="quick-links">
          <button type="button" className="quick-link" onClick={() => navigate("/messages")}>
            <MessageSquareText size={18} aria-hidden />
            <span><strong>消息中心</strong><small>报警与离线通知</small></span>
            <ChevronRight size={16} aria-hidden />
          </button>
          <button type="button" className="quick-link" onClick={() => setSettingsOpen(true)}>
            <ServerCog size={18} aria-hidden />
            <span><strong>服务设置</strong><small>{mode === "mock" ? "mock 数据源" : "真实后端 /api/v1"}</small></span>
            <ChevronRight size={16} aria-hidden />
          </button>
        </div>

        <section className="card brand-story" aria-label="品牌故事">
          <p className="brand-story__line">{BRAND_TAGLINE}</p>
          <p className="brand-story__text">
            ParTrace Vision 从一个校园快递驿站出发：摄像头记录了一切，寻找却要翻几十分钟监控。
            我们让 AI 理解画面、理解你想找什么——说出一句话，就能找到物品最后出现的位置，
            甚至还原它经过的路径。从驿站到物流、城市与家庭，寻找将不再局限于一个行业。
          </p>
          <p className="brand-story__en">“{BRAND_SLOGAN}” · Anything You Need to Find. Anywhere You Need to Look.</p>
        </section>

        <h2 className="list-title">审核记录</h2>
        <section className="card">
          {reviews.error ? (
            <ErrorState error={reviews.error} title="审核记录读取失败" onRetry={reviews.reload} />
          ) : !reviews.data ? (
            <Spinner label="正在读取审核记录…" />
          ) : items.length === 0 ? (
            <EmptyState title={keyword.trim() ? "没有匹配的审核记录" : "暂无审核记录"}
              detail="在事件详情页完成人工审核后,记录会显示在这里。" />
          ) : (
            <ul className="review-list">
              {items.map((review) => (
                <li key={review.review_id}>
                  <button type="button" className="review-item" onClick={() => setSelected(review)}>
                    <span className="review-item__body">
                      <span className="review-item__head">
                        <Tag tone={DECISION_TONE[review.decision]}>{DECISION_LABEL[review.decision]}</Tag>
                        <span className="muted">{timeLabel(review.created_at)}</span>
                      </span>
                      <span className="id-line mono">事件 {review.event_id}</span>
                      {review.note && <span className="review-item__note">{review.note}</span>}
                    </span>
                    <ChevronRight size={17} aria-hidden />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
        <p className="page-footnote">人工决定与原始事件分开保存,不修改检测结果。</p>
      </main>
      <BottomNav />

      {settingsOpen && <ServiceSettingsSheet onClose={() => setSettingsOpen(false)} />}
      {selected && (
        <Sheet title="审核详情" onClose={() => setSelected(null)}>
          <div className="detail-rows">
            <div><span>结论</span><Tag tone={DECISION_TONE[selected.decision]}>{DECISION_LABEL[selected.decision]}</Tag></div>
            <div><span>事件</span><code>{selected.event_id}</code></div>
            <div><span>区域</span><span>{selected.query.zone_id}</span></div>
            <div><span>核查人</span><span>{selected.reviewer_id}</span></div>
            <div><span>时间</span><span>{timeLabel(selected.created_at)}</span></div>
            <div><span>备注</span><p>{selected.note ?? "无备注"}</p></div>
          </div>
          <button type="button" className="btn btn--primary btn--block"
            onClick={() => { setSelected(null); navigate(`/events/${encodeURIComponent(selected.event_id)}`); }}>
            查看对应事件
          </button>
        </Sheet>
      )}
    </div>
  );
}

function ServiceSettingsSheet({ onClose }: { onClose: () => void }) {
  const [mode, setMode] = useState<ServiceMode>(() => getServiceConfig().mode);
  const [baseUrl, setBaseUrl] = useState(() => getServiceConfig().baseUrl);
  const [bearer, setBearer] = useState(() => getServiceConfig().bearer);
  const [testResult, setTestResult] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);

  const save = () => {
    saveServiceConfig({ mode, baseUrl, bearer });
    onClose();
  };

  const test = async () => {
    saveServiceConfig({ mode, baseUrl, bearer });
    setTesting(true);
    setTestResult(null);
    try {
      const user = await getUser();
      setTestResult(`连接成功:${user.display_name ?? user.user_id}`);
    } catch (error) {
      setTestResult(`连接失败:${error instanceof Error ? error.message : "未知错误"}`);
    } finally {
      setTesting(false);
    }
  };

  return (
    <Sheet title="服务设置" onClose={onClose}
      footer={<button type="button" className="btn btn--primary btn--block" onClick={save}>保存配置</button>}>
      <div className="field-group">
        <span className="field__label"><Database size={15} aria-hidden />数据源模式</span>
        <div className="segmented" role="radiogroup" aria-label="数据源模式">
          <button type="button" role="radio" aria-checked={mode === "mock"}
            className={"segmented__item" + (mode === "mock" ? " is-active" : "")}
            onClick={() => setMode("mock")}>演示数据(mock)</button>
          <button type="button" role="radio" aria-checked={mode === "real"}
            className={"segmented__item" + (mode === "real" ? " is-active" : "")}
            onClick={() => setMode("real")}>真实后端</button>
        </div>
        <p className="sheet-note">
          {mode === "mock"
            ? "当前使用内置 mock 数据,无需后端即可完整演示全部页面与 AI 追溯流程。"
            : "请求同源 /api/v1(开发环境由 Vite 代理到 VITE_API_BASE)。"}
        </p>
      </div>
      <label className="field">
        <span className="field__label"><ServerCog size={15} aria-hidden />服务地址</span>
        <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)}
          placeholder="/api/v1" inputMode="url" aria-label="服务地址" />
      </label>
      <label className="field">
        <span className="field__label"><ShieldCheck size={15} aria-hidden />访问凭据(Bearer)</span>
        <input type="password" value={bearer} onChange={(e) => setBearer(e.target.value)}
          placeholder={mode === "mock" ? "mock 模式不需要" : "粘贴后端 Bearer Token"} aria-label="访问凭据" />
      </label>
      <button type="button" className="btn btn--ghost btn--block" onClick={() => void test()} disabled={testing}>
        {testing ? "测试中…" : "保存并测试连接"}
      </button>
      {testResult && <p className="sheet-note" role="status">{testResult}</p>}
    </Sheet>
  );
}
