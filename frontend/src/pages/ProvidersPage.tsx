import { useEffect, useRef, useState } from "react";
import { Alert, Button, Checkbox, Input, Popconfirm, Radio, Select, Switch, Tag } from "antd";
import { ApiOutlined, LaptopOutlined, PlusOutlined } from "@ant-design/icons";
import { useNavigate } from "react-router-dom";
import { ProbeStatus, type ProbeState } from "./ProbeStatus";
import { checkProvider, providers, type Profile, type Provider } from "../api/providers";
import { modelPricing, pricingDate, silicon } from "./providerPricing";
import "./providers.css";

const initial: Profile = { display_name: "硅基流动", preset: "siliconflow", base_url: silicon, enabled: true, models: [] };
const labels = { disabled: "未启用", configured: "已保存密钥", missing_key: "待填密钥", invalid: "配置异常" };

export default function ProvidersPage() {
  const navigate = useNavigate();
  const [rows, setRows] = useState<Provider[]>([]);
  const [current, setCurrent] = useState<Provider>();
  const [profile, setProfile] = useState(initial);
  const [secret, setSecret] = useState("");
  const [rememberKey, setRememberKey] = useState(false);
  const [deviceStore, setDeviceStore] = useState<"macos" | "windows" | null>(null);
  const [choices, setChoices] = useState<string[]>([]);
  const [showSettings, setShowSettings] = useState(false);
  const [editKey, setEditKey] = useState(false);
  const [panel, setPanel] = useState<"models" | "test">();
  const [testModel, setTestModel] = useState<string>();
  const pricing = modelPricing(profile, choices);
  const [probe, setProbe] = useState<ProbeState>();
  const active = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState("load");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const profileChanged = JSON.stringify(profile) !== JSON.stringify(current?.profile ?? initial);
  const rememberChanged = !!deviceStore && rememberKey !== !!current?.remember_key;
  const dirty = !!secret || profileChanged || rememberChanged;

  const retained = current?.has_api_key && profile.base_url === current.profile?.base_url;

  const savedModels = current?.profile?.models ?? [];
  const modelsChanged = JSON.stringify(profile.models) !== JSON.stringify(savedModels);
  const settingsChanged = !current ||
    JSON.stringify({ ...profile, models: savedModels }) !== JSON.stringify(current.profile);
  const pendingSettings = settingsChanged || !!secret || rememberChanged;
  const valid = !!profile.display_name.trim() && !!profile.base_url.trim();
  const validKey = /^[!-~]{1,4096}$/.test(secret);
  const canSaveSettings = valid && (!secret || validKey) &&
    (validKey || retained || !profile.enabled) && (!rememberKey || validKey || retained) &&
    !(deviceStore === "windows" && rememberKey && secret.length > 2560);
  const ready = current?.status === "configured" && !pendingSettings;

  const probeOptions = modelPricing(profile, savedModels).options;
  const selectedTest = testModel && savedModels.includes(testModel) ? testModel : savedModels[0];

  function open(row?: Provider) {
    setCurrent(row);
    setProfile(row?.profile ?? initial);
    setProbe(undefined);
    setShowSettings(!row || row.status === "invalid");
    setEditKey(!row?.has_api_key);
    setRememberKey(!!row?.remember_key);
    setPanel(undefined);
    setTestModel(undefined);
    setChoices([]); setSecret(""); setNotice(""); setError("");
  }
  function choose(row?: Provider) {
    if (!dirty || window.confirm("放弃尚未保存的修改？")) open(row);
  }
  function change(patch: Partial<Profile>) {
    if (patch.base_url !== undefined) {
      setSecret(""); setChoices([]); setEditKey(true);
      setRememberKey(patch.base_url === current?.profile?.base_url && !!current?.remember_key);
      setPanel(undefined);
      patch = { ...patch, models: [] };
    }
    setProbe(undefined);
    setProfile(p => ({ ...p, ...patch }));
    setNotice(""); setError("");
  }
  useEffect(() => {
    let live = true;
    providers.list().then(({ external_providers, device_key_store }) => {
      if (live) {
        setRows(external_providers);
        setDeviceStore(device_key_store ?? null);
        const requested = new URLSearchParams(window.location.search).get("provider");
        open(external_providers.find(row => row.provider_id === requested) ?? external_providers[0]);
      }
    }).catch(e => { if (live) setError(e.message); }).finally(() => { if (live) setBusy(""); });
    return () => { live = false; active.current?.abort(); };
  }, []);

  async function run(action: string, operation: () => Promise<void>) {
    if (busy) return;
    setBusy(action); setError(""); setNotice("");
    try { await operation(); }
    catch (e) { setError(e instanceof Error ? e.message : "请求失败，请重试"); }
    finally { setBusy(""); }
  }
  async function persist(nextProfile = profile) {
    const preference = deviceStore && (secret || rememberChanged) ? rememberKey : undefined;
    const saved = current && nextProfile === profile && !profileChanged && (secret || rememberChanged)
      ? await providers.setCredential(current, secret || undefined, preference)
      : await providers.save(current, nextProfile, secret || undefined, preference);
    setRows(current ? rows.map(row => row === current ? saved : row) : [...rows, saved]);
    setCurrent(saved);
    setProfile(saved.profile ?? initial);
    setSecret("");
    setEditKey(!saved.has_api_key);
    setRememberKey(!!saved.remember_key);
    setShowSettings(false);
    setProbe(undefined);
    return saved;
  }

  function verify(model?: string) {
    if (!current || !ready || busy || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    void run(model ? "test" : "list", async () => {
      setProbe(undefined);
      try {
        const started = performance.now();
        setProbe({ model, started, times: {} });
        try {
          const result = await checkProvider(current, model, controller.signal, event => {
            setProbe(p => p && ({ ...p, times: { ...p.times, [event.stage]: event.ms } }));
          });
          controller.signal.throwIfAborted();
          if (!model) {
            setChoices(result.models ?? []);
            if (!result.models?.length) setNotice("目录为空，可手动输入模型 ID 后按回车。");
          }
          setProbe(p => p && ({ ...p, finished: result.ms ?? Math.round(performance.now() - started) }));
        } catch (e) {
          const cancelled = controller.signal.aborted;
          setProbe(p => p && ({ ...p, cancelled, finished: p.times.error ?? Math.round(performance.now() - started),
            error: cancelled ? undefined : e instanceof Error ? e.message : "请求失败" }));
        }
      } finally {
        active.current = null;
      }
    });
  }
  return <section className="providers">
    <div className="providers-inner">
      <h1>模型服务</h1>
      <p>在这里添加在线服务和模型。新对话默认使用本机 Ollama。</p>
      <div className="providers-grid">
        <aside>
          <div className="provider-local">
            <div className="row-gap"><LaptopOutlined /><strong>Ollama</strong><Tag>默认</Tag></div>
            <small>本机推理 · 在对话页选择模型</small>
          </div>
          <Button block icon={<PlusOutlined />} disabled={!!busy} onClick={() => choose()}>添加服务</Button>
          {rows.map(row => <button key={row.provider_id} className="provider-row" disabled={!!busy}
            aria-pressed={row === current} onClick={() => choose(row)}>
            <strong>{row.profile?.display_name ?? "无效配置"}</strong>
            <span>{labels[row.status]} · {row.profile?.models.length ?? 0} 个模型</span>
          </button>)}
        </aside>
        <article>
          <div className="row-gap provider-heading">
            <ApiOutlined />
            <h2>{current?.profile?.display_name || "添加在线服务"}</h2>
            {current && <Tag>{ready && savedModels.length ? "可用于对话" : labels[current.status]}</Tag>}
            {current && <Button className="push-right" type="text" disabled={!!busy || modelsChanged}
              aria-expanded={showSettings} onClick={() => setShowSettings(!showSettings)}>
              {showSettings ? "收起服务设置" : "服务设置"}
            </Button>}
          </div>
          {showSettings && <div className="provider-section provider-form">
            <Radio.Group aria-label="服务类型" disabled={!!busy} value={profile.preset} onChange={e => {
              const preset = e.target.value;
              change({ ...initial, preset, ...(preset === "custom" ? { base_url: "", display_name: "" } : {}) });
            }}>
              <Radio value="siliconflow">硅基流动</Radio><Radio value="custom">自定义服务</Radio>
            </Radio.Group>
            <label htmlFor="provider-name">服务名称</label>
            <Input id="provider-name" disabled={!!busy} value={profile.display_name} maxLength={80}
              placeholder="我的网关" onChange={e => change({ display_name: e.target.value })} />
            <label htmlFor="provider-url">API 基础地址</label>
            <Input id="provider-url" value={profile.base_url} disabled={!!busy} readOnly={profile.preset === "siliconflow"}
              placeholder="https://gateway.example.com/v1" onChange={e => change({ base_url: e.target.value })} />
            {profile.preset === "custom" && <small>填写兼容 OpenAI 的基础地址，例如以 /v1 结尾。修改地址会清空当前密钥和模型。</small>}
            <div className="row-gap">
              <Switch id="provider-enabled" aria-label="启用服务" checked={profile.enabled} disabled={!!busy}
                onChange={enabled => change({ enabled })} />
              <label htmlFor="provider-enabled">启用服务</label>
              {current && <Popconfirm title="删除此服务及本机密钥？" okText="删除" cancelText="取消"
                onConfirm={() => run("delete", async () => {
                  await providers.remove(current);
                  const rest = rows.filter(r => r !== current); setRows(rest); open(rest[0]);
                })}>
                <Button className="push-right" danger type="text" disabled={!!busy}>删除服务</Button>
              </Popconfirm>}
            </div>
          </div>}

          <div className="provider-section provider-form">
            {editKey || !retained ? <>
              <label htmlFor="provider-key">API Key</label>
              {current?.status === "missing_key" && !secret &&
                <p>{current.remember_key ? "系统凭据库暂未提供密钥。可以重新填写后保存。" :
                  savedModels.length ? "模型已经保存。填回 API Key，保存后就能去对话使用。" :
                  "填入自己的 API Key，保存后就可以添加模型。"}</p>}
              <Input.Password id="provider-key" aria-describedby="provider-key-hint" autoComplete="new-password"
                disabled={!!busy || modelsChanged} value={secret} status={secret && !validKey ? "error" : undefined}
                placeholder={retained ? "输入新的 API Key" : "粘贴你的 API Key"}
                onChange={e => {
                  setSecret(e.target.value.trim()); setChoices([]);
                  setPanel(undefined); setProbe(undefined); setNotice(""); setError("");
                }} />
              {deviceStore && <Checkbox checked={rememberKey} disabled={!!busy || modelsChanged}
                onChange={e => { setRememberKey(e.target.checked); setNotice(""); setError(""); }}>
                保存在此设备，重启后自动恢复
              </Checkbox>}
              <small id="provider-key-hint">{secret && !validKey ? "API Key 不能含空格或换行。" :
                deviceStore === "windows" && rememberKey && secret.length > 2560
                  ? "Windows 凭据管理器最多保存 2560 字节，请取消勾选以在本次使用。" :
                rememberKey && deviceStore
                  ? `Key 将保存到本机${deviceStore === "windows" ? " Windows 凭据管理器" : " macOS 钥匙串"}。` :
                current?.credential_storage === "launch" ? "启动环境提供的 Key 会在重启时恢复。" :
                "Key 在本次运行期间有效。保存是本机操作。"}</small>
              {retained && !pendingSettings && <Button type="link" className="provider-link"
                disabled={!!busy} onClick={() => setEditKey(false)}>取消</Button>}
            </> : <div className="row-gap">
              <span>API Key {current?.credential_storage === "launch" ? "由启动环境提供" :
                current?.credential_storage === "device" ? "已保存在此设备" : "本次运行有效"}</span>
              <Button className="push-right" type="text" disabled={!!busy || modelsChanged} onClick={() => {
                setEditKey(true); setPanel(undefined); setProbe(undefined);
              }}>管理密钥</Button>
            </div>}
            {current && showSettings && !pendingSettings && (retained || current.remember_key) &&
              <Popconfirm title={current.remember_key ? "清除设备上保存的密钥？" : "清除当前密钥？"}
                okText="清除" cancelText="取消"
                onConfirm={() => run("save", async () => {
                  const saved = await providers.setCredential(current, null);
                  setRows(rows.map(row => row === current ? saved : row));
                  open(saved);
                  setNotice("已清除当前密钥。");
                })}>
                <Button className="provider-link" type="text" disabled={!!busy || modelsChanged} danger>清除密钥</Button>
              </Popconfirm>}
            {current?.status === "disabled" && retained && !pendingSettings &&
              <div className="row-gap provider-actions">
                <Button type="primary" loading={busy === "save"} disabled={!!busy} onClick={() => run("save", async () => {
                  await persist({ ...profile, enabled: true });
                  setNotice(savedModels.length ? "已启用，可以去对话选择模型。" : "已启用，接下来可以添加模型。");
                })}>启用服务</Button>
              </div>}
            {pendingSettings && <div className="row-gap provider-actions">
              <Button type="primary" loading={busy === "save"} disabled={!!busy || !canSaveSettings}
                onClick={() => run("save", async () => {
                  const saved = await persist();
                  setPanel(undefined);
                  setNotice(saved.status === "configured" ? (saved.credential_storage === "device" ?
                      "密钥已保存在此设备。下一步可" : "已保存。下一步可") +
                      (saved.profile?.models.length ? "去对话选择模型。" : "添加要在对话里使用的模型。") :
                      "服务配置已保存。");
                })}>{settingsChanged ? "保存服务" : "保存密钥"}</Button>
            </div>}
          </div>

          {(notice || error) && <Alert showIcon type={error ? "error" : "success"} message={error || notice} />}

          <div className="provider-section provider-form">
            <h3>对话模型</h3>
            {savedModels.length > 0 && panel !== "models" && <div className="provider-models">
              {savedModels.map(value => <Tag key={value}>{pricing.render({ value })}</Tag>)}
            </div>}
            {savedModels.length === 0 && !ready && <p>服务就绪后，可以挑选要显示在对话页里的模型。</p>}
            {ready && panel !== "models" && <>
              {savedModels.length ? <div className="row-gap provider-actions">
                <Button type={panel === "test" ? "default" : "primary"} disabled={!!busy}
                  onClick={() => navigate("/")}>去对话选择模型</Button>
                <Button type="text" disabled={!!busy} aria-expanded={panel === "test"} onClick={() => {
                  setPanel(panel === "test" ? undefined : "test"); setProbe(undefined);
                }}>{panel === "test" ? "收起连接测试" : "测试连接"}</Button>
                <Button type="text" disabled={!!busy} onClick={() => { setPanel("models"); setProbe(undefined); }}>管理模型</Button>
              </div> : <>
                <p>先添加至少一个文本模型，保存后就能在对话页选用。</p>
                <div className="row-gap provider-actions">
                  <Button type="primary" disabled={!!busy} onClick={() => { setPanel("models"); verify(); }}>从服务商选模型</Button>
                  <Button type="text" disabled={!!busy} onClick={() => setPanel("models")}>手动填写模型 ID</Button>
                </div>
              </>}
            </>}
            {ready && panel === "models" && <>
              <label htmlFor="provider-models">选择要在对话中显示的模型</label>
              <Select id="provider-models" mode="tags" value={profile.models} disabled={!!busy}
                placeholder={choices.length ? "搜索或选择模型" : "输入模型 ID，按回车添加"}
                tokenSeparators={[",","，"]} maxCount={100}
                options={pricing.options} optionRender={pricing.render} labelRender={pricing.render}
                onChange={models => change({ models: [...new Set(models.map(id => id.trim()).filter(Boolean))] })} />
              {choices.length > 0 && <small>已获取 {choices.length} 个
                {pricing.count > 0 && `，其中 ${pricing.count} 个已标注免费并置顶`}。</small>}
              {pricing.official && <small>免费标识核对于 {pricingDate}。费用以
                <a href="https://www.siliconflow.cn/pricing" target="_blank" rel="noreferrer">硅基流动官方价格</a>为准。</small>}
              {probe && !probe.model && <ProbeStatus state={probe} cancel={() => active.current?.abort()} />}
              <div className="row-gap provider-actions">
                {modelsChanged && <Button type="primary" loading={busy === "save"} disabled={!!busy}
                  onClick={() => run("save", async () => {
                    const saved = await persist();
                    setPanel(undefined);
                    setNotice(saved.profile?.models.length ? "模型已保存，可以去对话选择。" : "已移除所有模型。");
                  })}>保存所选模型</Button>}
                <Button type={modelsChanged ? "default" : "primary"} disabled={!!busy}
                  loading={busy === "list"} onClick={() => verify()}>{choices.length ? "刷新服务商列表" : "获取服务商列表"}</Button>
                <Button type="text" disabled={!!busy} onClick={() => {
                  setProfile(previous => ({ ...previous, models: savedModels }));
                  setPanel(undefined); setProbe(undefined); setNotice(""); setError("");
                }}>{modelsChanged ? "取消修改" : "返回"}</Button>
              </div>
              {!choices.length && !modelsChanged && !probe && <small>获取列表会向服务商发送 Key，不调用模型推理。</small>}
            </>}
          </div>

          {ready && panel === "test" && selectedTest && <div className="provider-section provider-form">
            <h3>测试模型能否回复</h3>
            <small>测试为可选操作。会发送固定短句 Reply OK，可能计费。</small>
            <div className="row-gap provider-test-controls">
              <Select aria-label="选择测试模型" value={selectedTest} disabled={!!busy} options={probeOptions}
                optionRender={pricing.render} labelRender={pricing.render}
                onChange={value => { setTestModel(value); setProbe(undefined); }} />
              <Popconfirm title="发送一条测试消息？" okText="发送测试" cancelText="取消"
                disabled={!!busy} onConfirm={() => verify(selectedTest)}
                description={<div style={{ maxWidth: 300, overflowWrap: "anywhere" }}>
                  向 {profile.base_url}/chat/completions 的 {selectedTest} 发送 Reply OK。输出最多 64 tokens。
                </div>}>
                <Button type="primary" disabled={!!busy} loading={busy === "test"}>发送测试消息</Button>
              </Popconfirm>
            </div>
            {probe?.model && <ProbeStatus state={probe} cancel={() => active.current?.abort()} />}
          </div>}
        </article>
      </div>
    </div>
  </section>;
}
