"""Deterministic candidate ordering before expensive AI scoring."""
import re

AI = re.compile(r"machine[ -]?learning|\bml\b|\bai\b|\ba\.i\.\b|\bia\b|artificial intelligence|intelligence artificielle|künstliche intelligenz|apprentissage automatique|deep learning|\bllm\b|\bnlp\b|computer vision|\bvision\b|robotics perception|\bmlops\b|data scien\w*|generative|genai|\bki\b", re.I)
OFF = re.compile(r"warehouse|magazzino|lagerist|magasinier|\bretail\b|\bstore\b|customer service|recruiter|talent acquisition|\baudit\b|\btax\b|communication|\bbrand\b|\bevent\b|sales|marketing|finance|\bhr\b|human resources|accounting|supply chain|legal|business development", re.I)

def prerank_score(job: dict, cfg: dict) -> float:
    title, desc = str(job.get("title") or ""), str(job.get("description") or "")
    title_ai = len(AI.findall(title)); desc_ai = len(AI.findall(desc))
    research = bool(re.search(r"research", title, re.I))
    score = 12 * title_ai + 2 * min(5, desc_ai)
    if research and title_ai: score += 5
    rules = cfg.get("rules", {})
    try: duration = float(job.get("duration_hint") or 0)
    except (ValueError, TypeError): duration = 0
    if duration >= float(rules.get("min_duration_months", 0) or 0): score += 2
    if job.get("start_hint"): score += 1
    if OFF.search(title): score -= 25
    return score

def order_for_scoring(rows, cfg: dict, limit: int) -> list[dict]:
    ordered = [dict(r) for r in rows]
    ordered.sort(key=lambda r: (prerank_score(r, cfg), str(r.get("found_at") or "")), reverse=True)
    cap = max(1, (limit + 1) // 2)
    counts, result = {}, []
    for row in ordered:
        site = row.get("site") or "unknown"
        if counts.get(site, 0) < cap and len(result) < limit:
            result.append(row); counts[site] = counts.get(site, 0) + 1
    return result
