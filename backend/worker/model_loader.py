"""워커 시작 시 1회: PiDiNet/CLIP/DINOv3 로드.

- PiDiNet: 파라미터 1M 미만으로 가벼워서 Docker 이미지에 그대로 vendored(analysis/pidinet/).
  Supabase Storage에서 따로 받을 필요 없음.
- CLIP/DINOv3: HuggingFace/open_clip 허브에서 받는 모델이라, HF_HOME/TORCH_HOME을 공유
  볼륨(model-cache)으로 돌려서 "첫 워커가 받으면 이후 replica는 캐시 재사용"을 허브의
  자체 캐시 메커니즘으로 얻는다. 여러 replica가 동시에 최초 기동될 때 중복 다운로드
  방지는 filelock으로 감싼다(스펙 §3 요구사항).
"""

import os
from pathlib import Path

from filelock import FileLock

from shared.config import Settings


def configure_cache_dirs(settings: Settings) -> None:
    """torch/transformers 계열 라이브러리를 import하기 *전에* 호출해야 함."""
    cache_root = Path(settings.model_cache_dir)
    (cache_root / "hf").mkdir(parents=True, exist_ok=True)
    (cache_root / "torch").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(cache_root / "hf"))
    os.environ.setdefault("TORCH_HOME", str(cache_root / "torch"))


def load_models(settings: Settings):
    """PiDiNet/CLIP/DINOv3를 filelock으로 감싸서 로드. (model, clip_embed_fn, dinov3_embed_fn) 반환.

    analysis/pipeline.py의 기존 로더를 그대로 재사용한다(중복 구현 안 함) --
    분석 스크립트에서 이미 검증된 로직이라 워커에서도 똑같이 써야 함.
    """
    lock_path = Path(settings.model_cache_dir) / ".model-loader.lock"
    with FileLock(str(lock_path), timeout=600):
        from pidinet_sketch import load_pidinet
        from pipeline import clip_embed, dinov3_embed

        pidinet_model = load_pidinet()
    return pidinet_model, clip_embed, dinov3_embed
