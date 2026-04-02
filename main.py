"""
AI Code Review Assistant — FastAPI application.

Exposes static analysis over Python source, persists results to SQLite, and serves a small web UI.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from analyzer.ast_analyzer import analyze_python_source
from analyzer.complexity_checker import (
    compute_quality_score,
    estimate_algorithmic_complexity,
)
from database.db import get_db, init_db
from database.models import AnalysisResult as AnalysisResultRow

FRONTEND_DIR = Path(__file__).resolve().parent / "frontend"


class AnalyzeCodeRequest(BaseModel):
    """Payload for POST /analyze-code."""

    code: str = Field(..., description="Python source to analyze")


class AnalyzeCodeResponse(BaseModel):
    """Structured review: issues, score, suggestions, and complexity hints."""

    score: float
    issues: list[dict]
    suggestions: list[str]
    complexity_estimate: dict
    score_breakdown: dict
    metrics: dict


class HistoryItem(BaseModel):
    """One row from analysis history."""

    id: int
    score: float
    issues: list[dict]
    created_at: str
    code_preview: str


def _build_suggestions(issues: list[dict]) -> list[str]:
    """Collect unique, actionable suggestions from detected issues."""
    seen: set[str] = set()
    out: list[str] = []
    for issue in issues:
        sug = issue.get("suggestion")
        if sug and sug not in seen:
            seen.add(sug)
            out.append(sug)
    return out[:25]


def create_app() -> FastAPI:
    app = FastAPI(
        title="AI Code Review Assistant",
        description="Static Python analysis (AST), scoring, and history API.",
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.on_event("startup")
    def _startup() -> None:
        init_db()

    @app.post("/analyze-code", response_model=AnalyzeCodeResponse)
    def analyze_code(
        body: AnalyzeCodeRequest,
        db: Session = Depends(get_db),
    ) -> AnalyzeCodeResponse:
        try:
            result = analyze_python_source(body.code)
        except SyntaxError as e:
            raise HTTPException(
                status_code=400,
                detail={
                    "message": "Invalid Python syntax",
                    "lineno": e.lineno,
                    "offset": e.offset,
                    "text": e.text,
                },
            ) from e

        metrics = result.metrics
        breakdown = compute_quality_score(
            max_loop_nesting=metrics["max_loop_nesting"],
            long_function_count=metrics["long_function_count"],
            warning_count=metrics["warning_count"],
            smell_count=metrics.get("smell_count", 0),
        )
        complexity = estimate_algorithmic_complexity(result.max_loop_nesting)
        issues = result.issues
        suggestions = _build_suggestions(issues)

        row = AnalysisResultRow(
            code_text=body.code,
            score=breakdown.final_score,
            issues=json.dumps(issues),
        )
        db.add(row)
        db.commit()
        db.refresh(row)

        return AnalyzeCodeResponse(
            score=breakdown.final_score,
            issues=issues,
            suggestions=suggestions,
            complexity_estimate=complexity,
            score_breakdown={
                "base": breakdown.base,
                "nesting_penalty": breakdown.nesting_penalty,
                "long_function_penalty": breakdown.long_function_penalty,
                "warning_penalty": breakdown.warning_penalty,
                "smell_penalty": breakdown.smell_penalty,
                "final_score": breakdown.final_score,
            },
            metrics=metrics,
        )

    @app.get("/analysis-history", response_model=list[HistoryItem])
    def analysis_history(
        limit: int = 50,
        db: Session = Depends(get_db),
    ) -> list[HistoryItem]:
        limit = max(1, min(limit, 200))
        rows = (
            db.query(AnalysisResultRow)
            .order_by(AnalysisResultRow.id.desc())
            .limit(limit)
            .all()
        )
        out: list[HistoryItem] = []
        for r in rows:
            try:
                issues = json.loads(r.issues)
            except json.JSONDecodeError:
                issues = []
            preview = r.code_text[:200] + ("…" if len(r.code_text) > 200 else "")
            out.append(
                HistoryItem(
                    id=r.id,
                    score=r.score,
                    issues=issues,
                    created_at=r.created_at.isoformat() if r.created_at else "",
                    code_preview=preview,
                )
            )
        return out

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    if FRONTEND_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

        @app.get("/")
        async def serve_index() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "index.html")

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
