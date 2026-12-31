"""Codex model capabilities and naming-profile selection, independent of session state."""

TERRA_MODEL = "gpt-6.1-terra"


def catalog(server):
    models, cursor = [], None
    while True:
        page = server.call("model/list", includeHidden=False, limit=100, cursor=cursor)
        for item in page["data"]:
            if not item.get("hidden"):
                models.append(dict(
                    id=item["model"], name=item["displayName"],
                    efforts=[v["reasoningEffort"] for v in item["supportedReasoningEfforts"]],
                    default=item["defaultReasoningEffort"],
                    isDefault=bool(item.get("isDefault")),
                    supportsImage="image" in (item.get("inputModalities") or ["text","image"]),
                ))
        cursor = page.get("nextCursor")
        if not cursor:
            return models


def read_codex_config(server, *, strict=False):
    empty = {"is_third_party": False, "provider": "", "oss_provider": "", "default_model": "", "custom_models": []}
    try:
        res = server.call("config/read")
    except (RuntimeError, KeyError, TypeError, AttributeError):
        if strict:
            raise
        return empty
    cfg = (res or {}).get("config") or {}
    if not isinstance(cfg, dict):
        return empty
    provider = str(cfg.get("model_provider") or "").strip()
    oss_provider = str(cfg.get("oss_provider") or "").strip()
    is_third_party = bool((provider and provider.lower() != "openai") or oss_provider)
    custom_models = []
    seen = set()

    def add_custom(mid, prov):
        if isinstance(mid, str) and mid.strip() and mid not in seen:
            seen.add(mid)
            custom_models.append({
                "id": mid.strip(),
                "name": mid.strip(),
                "efforts": [],
                "default": "",
                "custom": True, "supportsImage": False,
                "provider": prov,
            })

    if is_third_party and cfg.get("model"):
        add_custom(cfg["model"], provider or oss_provider)
    profiles = cfg.get("profiles") or {}
    if isinstance(profiles, dict):
        for pname, pcfg in profiles.items():
            if not isinstance(pcfg, dict):
                continue
            p_prov = str(pcfg.get("model_provider") or pcfg.get("oss_provider") or provider or oss_provider or "").strip()
            p_is_tp = bool((p_prov and p_prov.lower() != "openai") or is_third_party)
            if p_is_tp and pcfg.get("model"):
                add_custom(pcfg["model"], p_prov or str(pname))
    return {
        "is_third_party": is_third_party,
        "provider": provider,
        "oss_provider": oss_provider,
        "default_model": str(cfg.get("model") or "").strip(),
        "custom_models": custom_models,
    }


def is_terra(model, codex_cfg):
    return (model["id"] == TERRA_MODEL and not model.get("custom")
            and not codex_cfg.get("is_third_party"))


def effort_options(model, codex_cfg):
    # Codex can omit "none" from model/list even though Terra accepts it on turn/start.
    efforts = model["efforts"]
    if is_terra(model, codex_cfg) and "none" not in efforts:
        return ["none", *efforts]
    return efforts


def naming_effort(model, codex_cfg):
    if is_terra(model, codex_cfg):
        return "none"
    return "low" if "low" in model["efforts"] else ""


def merge_models(models, codex_cfg):
    merged = [dict(m, efforts=effort_options(m, codex_cfg),
                   namingEffort=naming_effort(m, codex_cfg)) for m in models]
    known = {m["id"] for m in merged}
    for cm in codex_cfg.get("custom_models", []):
        if cm["id"] not in known:
            merged.append(cm)
            known.add(cm["id"])
    return merged


def pick_auto_model(models, codex_cfg):
    if codex_cfg.get("is_third_party"):
        # Keep parallel generation on the configured provider. Its model
        # catalog can include unrelated OpenAI models from other profiles.
        model = codex_cfg.get("default_model") or ""
        return model or "auto", model, "", True
    candidates = [m for m in models if not m.get("custom")]
    if not candidates:
        return "", "", "", False
    chosen = None
    for pred in (
        lambda m: "terra" in m["id"].lower(),
        lambda m: "sol" in m["id"].lower(),
        lambda m: "mini" in m["id"].lower() or "nano" in m["id"].lower(),
        lambda m: bool(m.get("isDefault")),
        lambda m: True,
    ):
        chosen = next((m for m in candidates if pred(m)), None)
        if chosen:
            break
    eff = naming_effort(chosen, codex_cfg) or chosen.get("default") or ""
    return chosen["id"], chosen["name"], eff, False


def resolve_effective_model(r, models, codex_cfg):
    raw = r["model"]
    if r["naming_mode"] == "follow":
        return "", "", False
    if raw == "auto":
        mid, _, auto_eff, custom = pick_auto_model(models, codex_cfg)
        if custom:
            return mid, "" if r["effort"] == "none" else r["effort"], True
        if not mid:
            return "", "", False
        m = next((item for item in models if item["id"] == mid), None)
        # Empty means model default, while "none" explicitly turns reasoning off.
        if not r["effort"] or (m and r["effort"] in effort_options(m, codex_cfg)):
            return mid, r["effort"], False
        return mid, auto_eff, False
    m = next((item for item in models if item["id"] == raw), None)
    is_custom = bool((m and m.get("custom")) or (not m and codex_cfg.get("is_third_party")))
    return raw, r["effort"], is_custom


def check_model(r, models, codex_cfg=None):
    if r["model"] in ("", "auto"):
        return
    m = next((m for m in models if m["id"] == r["model"]), None)
    if m:
        if m.get("custom"):
            return
        if r["effort"] and r["effort"] not in effort_options(m, codex_cfg or {}):
            raise ValueError("模型或推理强度当前不可用，请重新选择")
        return
    if codex_cfg and codex_cfg.get("is_third_party"):
        return
    raise ValueError("模型或推理强度当前不可用，请重新选择")
