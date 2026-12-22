"""First-pass and second-pass scoring steps for cascade matching."""

from __future__ import annotations

from typing import Dict, List

from .cascade_shared import (
    PairwiseMatch,
    classify_second_pass_score,
    consume,
    override_score,
    record_best,
    select_best,
)
from .defaults import STEP_EXACT, TIER_EXACT, TIER_PROBABLE, TIER_STRONG
from .pass1_markers import build_first_pass_markers
from .records import RecoConfig, RecoRow
from .scorer import score_pair


def exact_step(
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    pass1_probable_matches: List[PairwiseMatch],
    deferred_matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
) -> None:
    by_invoice: Dict[str, List[RecoRow]] = {}
    for row_id in unmatched_satellite:
        row = satellite_rows[row_id]
        by_invoice.setdefault(row.invoice_no_norm, []).append(row)
    for anchor_id in list(unmatched_anchor):
        anchor_row = anchor_rows[anchor_id]
        candidates = [
            row
            for row in by_invoice.get(anchor_row.invoice_no_norm, [])
            if row.row_id in unmatched_satellite
            and (not anchor_row.gstin or not row.gstin or anchor_row.gstin == row.gstin)
            and anchor_row.invoice_date == row.invoice_date
        ]
        _handle_first_pass_match(
            anchor_row=anchor_row,
            best_match=select_best(anchor_row, candidates, config, satellite_dataset_id, anchor_best, satellite_best),
            config=config,
            matches=matches,
            pass1_probable_matches=pass1_probable_matches,
            deferred_matches=deferred_matches,
            unmatched_anchor=unmatched_anchor,
            unmatched_satellite=unmatched_satellite,
            step_counts=step_counts,
            step_name=STEP_EXACT,
            probable_step=f"{STEP_EXACT}_probable",
            second_pass_step="pass2_exact",
        )


def filtered_step(
    anchor_rows: Dict[str, RecoRow],
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    matches: List[PairwiseMatch],
    pass1_probable_matches: List[PairwiseMatch],
    deferred_matches: List[PairwiseMatch],
    step_counts: Dict[str, int],
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
    step_name: str,
    second_pass_step: str,
    probable_step: str,
    predicate,
) -> None:
    for anchor_id in list(unmatched_anchor):
        anchor_row = anchor_rows[anchor_id]
        candidates = [satellite_rows[row_id] for row_id in unmatched_satellite if predicate(anchor_row, satellite_rows[row_id])]
        _handle_first_pass_match(
            anchor_row=anchor_row,
            best_match=select_best(anchor_row, candidates, config, satellite_dataset_id, anchor_best, satellite_best),
            config=config,
            matches=matches,
            pass1_probable_matches=pass1_probable_matches,
            deferred_matches=deferred_matches,
            unmatched_anchor=unmatched_anchor,
            unmatched_satellite=unmatched_satellite,
            step_counts=step_counts,
            step_name=step_name,
            probable_step=probable_step,
            second_pass_step=second_pass_step,
        )


def score_second_pass(
    pass1_probable_matches: List[PairwiseMatch],
    deferred_matches: List[PairwiseMatch],
    matches: List[PairwiseMatch],
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    step_counts: Dict[str, int],
    config: RecoConfig,
    second_pass_matches: List[PairwiseMatch],
) -> None:
    if config.second_pass_use_probable:
        for match in pass1_probable_matches:
            upgraded = classify_second_pass_score(match["score"], config, preserve_probable=True)
            if upgraded is None:
                continue
            current_step = str(match.get("match_step") or "")
            next_step = str(match.get("second_pass_step") or current_step)
            if current_step:
                step_counts[current_step] = max(0, step_counts.get(current_step, 0) - 1)
                if step_counts[current_step] == 0:
                    step_counts.pop(current_step, None)
            match["score"] = upgraded
            match["match_step"] = next_step
            step_counts[next_step] = step_counts.get(next_step, 0) + 1
            second_pass_matches.append(match)

    if not config.second_pass_use_mismatch:
        return

    candidate_scores: Dict[tuple[str, str], PairwiseMatch] = {}
    best_anchor_choice: Dict[str, tuple[float, str]] = {}
    best_sat_choice: Dict[str, tuple[float, str]] = {}
    for match in deferred_matches:
        anchor_id = str(match["anchor_row_id"])
        satellite_id = str(match["satellite_row_id"])
        if anchor_id not in unmatched_anchor or satellite_id not in unmatched_satellite:
            continue
        classified = classify_second_pass_score(match["score"], config, preserve_probable=False)
        if classified is None:
            continue
        match["score"] = classified
        candidate_scores[(anchor_id, satellite_id)] = match
        if classified.total > best_anchor_choice.get(anchor_id, (float("-inf"), ""))[0]:
            best_anchor_choice[anchor_id] = (classified.total, satellite_id)
        if classified.total > best_sat_choice.get(satellite_id, (float("-inf"), ""))[0]:
            best_sat_choice[satellite_id] = (classified.total, anchor_id)

    accepted = [
        match
        for (anchor_id, satellite_id), match in candidate_scores.items()
        if best_anchor_choice.get(anchor_id, ("", ""))[1] == satellite_id
        and best_sat_choice.get(satellite_id, ("", ""))[1] == anchor_id
    ]
    accepted.sort(key=lambda item: item["score"].total, reverse=True)
    for match in accepted:
        if match["anchor_row_id"] not in unmatched_anchor or match["satellite_row_id"] not in unmatched_satellite:
            continue
        step = str(match.get("second_pass_step") or match.get("match_step") or "")
        consume(match, matches, unmatched_anchor, unmatched_satellite, step_counts, step)
        second_pass_matches.append(match)


def rerank_second_pass_matches(
    second_pass_matches: List[PairwiseMatch],
    unmatched_satellite: set[str],
    satellite_rows: Dict[str, RecoRow],
    config: RecoConfig,
    satellite_dataset_id: str,
    anchor_best: Dict[str, tuple[float, str]],
    satellite_best: Dict[str, tuple[float, str]],
) -> int:
    reranked = 0
    for match in second_pass_matches:
        anchor_row = match["anchor_row"]
        current_score = match["score"].total
        best_replacement = None
        best_score = current_score
        for row_id in list(unmatched_satellite):
            satellite_row = satellite_rows[row_id]
            score = score_pair(anchor_row, satellite_row, config)
            record_best(anchor_best, anchor_row.row_id, f"{satellite_dataset_id}:{satellite_row.row_id}", score.total)
            record_best(satellite_best, satellite_row.row_id, anchor_row.row_id, score.total)
            if score.total > best_score:
                best_score = score.total
                best_replacement = (satellite_row, score)
        if best_replacement is None:
            continue
        replacement_row, replacement_score = best_replacement
        upgraded = classify_second_pass_score(replacement_score, config, preserve_probable=False)
        if upgraded is None:
            continue
        unmatched_satellite.add(str(match["satellite_row_id"]))
        unmatched_satellite.discard(replacement_row.row_id)
        match["satellite_row_id"] = replacement_row.row_id
        match["satellite_row"] = replacement_row
        match["score"] = upgraded
        match["match_step"] = "pass3_reranked"
        reranked += 1
    return reranked


def _handle_first_pass_match(
    *,
    anchor_row: RecoRow,
    best_match: PairwiseMatch | None,
    config: RecoConfig,
    matches: List[PairwiseMatch],
    pass1_probable_matches: List[PairwiseMatch],
    deferred_matches: List[PairwiseMatch],
    unmatched_anchor: set[str],
    unmatched_satellite: set[str],
    step_counts: Dict[str, int],
    step_name: str,
    probable_step: str,
    second_pass_step: str,
) -> None:
    if not best_match:
        return
    score = best_match["score"]
    band = str(getattr(score, "first_pass_band", "") or "")
    if not band:
        band = str(build_first_pass_markers(anchor_row, best_match["satellite_row"], config).get("first_pass_band") or "mismatch")
    strong_step = step_name
    probable_step_name = probable_step
    if step_name == STEP_EXACT and str(getattr(score, "invoice_marker_band", "") or "") == "strong":
        strong_step = "pass1_norm_inv"
        probable_step_name = "pass1_norm_inv_probable"
    if band == "exact":
        best_match["score"] = override_score(best_match["score"], tier=TIER_EXACT, reason="pass1_exact")
        consume(best_match, matches, unmatched_anchor, unmatched_satellite, step_counts, step_name)
        return
    if band == "strong":
        best_match["score"] = override_score(best_match["score"], tier=TIER_STRONG, reason="pass1_strong")
        consume(best_match, matches, unmatched_anchor, unmatched_satellite, step_counts, strong_step)
        return
    if band == "probable":
        best_match["score"] = override_score(best_match["score"], tier=TIER_PROBABLE, reason="pass1_probable")
        best_match["first_pass_band"] = band
        best_match["second_pass_step"] = second_pass_step
        consume(best_match, matches, unmatched_anchor, unmatched_satellite, step_counts, probable_step_name)
        pass1_probable_matches.append(best_match)
        return
    best_match["first_pass_band"] = band
    best_match["second_pass_step"] = second_pass_step
    deferred_matches.append(best_match)
