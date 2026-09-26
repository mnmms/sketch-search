"""장/단스탠드 검색 성능 추가 분석 전체 실행기. 스케치가 늘면 --per-label 값만 바꿔서 다시 실행하면 된다.

  python run_all.py                    # 라벨당 112개 (기본)
  python run_all.py --per-label 120    # 라벨당 120개 (결과는 out/n120/ 에 따로 저장, n88은 유지)
  python run_all.py --per-label 0      # 제한 없이 전부 사용

순서: (1) 카탈로그 인덱스 증분 빌드 (2) 기본 성능/분포 (3) 실패 원인 (4) CLIP 가중치 스윕 (5) 배경 제거 시각화
      (6) --journal-dir 지정 시 그림/요약을 그 폴더로 복사
라벨당 개수보다 스케치가 적으면 있는 만큼만 쓴다(예: 장 88개뿐인데 120 지정 시 장은 88개).
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_JOURNAL = ""  # 결과를 추가로 복사할 폴더(예: 개인 일지). 기본은 복사 안 함


def run(script, *extra, env=None):
    print(f"\n===== {script} {' '.join(extra)} =====", flush=True)
    subprocess.run([sys.executable, str(HERE / script), *extra], check=True, env=env, cwd=HERE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-label", type=int, default=112, help="라벨(장/단)별 사용 스케치 수, 0이면 전부")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--journal-dir", default=DEFAULT_JOURNAL, help="결과 복사 위치(빈 문자열이면 복사 안 함)")
    args = ap.parse_args()

    n = args.per_label
    out = HERE / "out" / (f"n{n}" if n else "all")
    out.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "STAND_ANALYSIS_OUT": str(out), "PYTHONIOENCODING": "utf-8"}
    opts = ["--per-label", str(n), "--seed", str(args.seed)] if n else ["--seed", str(args.seed)]

    run("build_stand_index.py", env=env)
    run("build_rembg_index.py", env=env)
    run("analyze_stand.py", *opts, env=env)
    run("analyze_failures.py", *opts, env=env)
    run("analyze_clip_weight.py", *opts, env=env)
    run("analyze_domain_gap.py", *opts, env=env)
    run("visualize_rembg.py", *opts, env=env)

    if args.journal_dir:
        dst = Path(args.journal_dir) / f"stand_sketch_to_product_search_analysis_{out.name}"
        dst.mkdir(parents=True, exist_ok=True)
        for f in [*out.glob("*.png"), *out.glob("*.txt")]:
            shutil.copy2(f, dst / f.name)
        print(f"\n복사 완료: {dst}")
    print(f"\n결과 폴더: {out}")


if __name__ == "__main__":
    main()
