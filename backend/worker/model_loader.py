"""워커 시작 시 1회: PiDiNet/CLIP/DINOv3 로드 + 장/단스탠드 CLIP 어댑터 로드.

- PiDiNet: 파라미터 1M 미만으로 가벼워서 Docker 이미지에 그대로 vendored(analysis/pidinet/).
  Supabase Storage에서 따로 받을 필요 없음.
- CLIP/DINOv3: HuggingFace/open_clip 허브에서 받는 모델이라, HF_HOME/TORCH_HOME을 공유
  볼륨(model-cache)으로 돌려서 "첫 워커가 받으면 이후 replica는 캐시 재사용"을 허브의
  자체 캐시 메커니즘으로 얻는다. 여러 replica가 동시에 최초 기동될 때 중복 다운로드
  방지는 filelock으로 감싼다(스펙 §3 요구사항).
- 어댑터(ProjectionHead): analysis/train_adapter_stand.py로 장/단스탠드 손그림 233개 +
  합성데이터로 학습한 CLIP 쿼리 보정용 작은 잔차 MLP(analysis/finetune_projection.py의
  ProjectionHead와 동일 구조, 체크포인트만 로드). 장/단스탠드 카탈로그로만 학습돼서 다른
  카테고리 쿼리에서는 검증 안 됨 -- 현재는 모든 손그림 검색에 무조건 적용(카테고리를 미리
  아는 경로가 아직 없어서 분기 불가, EXPERIMENTS.md §5-7 참고). 체크포인트 없으면 조용히
  건너뛰고 원래 CLIP 그대로 씀(신규 배포 환경에서 체크포인트 아직 없을 때 워커가 죽지 않게).
"""

import os
from pathlib import Path

import torch
import torch.nn as nn
from filelock import FileLock

from shared.config import Settings

CKPT_PATH = Path(__file__).resolve().parents[2] / "analysis" / "checkpoints" / "projection_head_stand.pt"


def configure_cache_dirs(settings: Settings) -> None:
    """torch/transformers 계열 라이브러리를 import하기 *전에* 호출해야 함."""
    cache_root = Path(settings.model_cache_dir)
    (cache_root / "hf").mkdir(parents=True, exist_ok=True)
    (cache_root / "torch").mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(cache_root / "hf"))
    os.environ.setdefault("TORCH_HOME", str(cache_root / "torch"))


class ProjectionHead(nn.Module):
    """analysis/finetune_projection.py의 ProjectionHead와 동일 구조(가벼워서 여기 복제,
    합성데이터 생성용 cv2/PCA 의존성까지 워커에 끌고 오지 않기 위함). worker/retrain.py도 이걸 씀."""

    def __init__(self, dim: int = 512, hidden: int = 256):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(dim, hidden), nn.ReLU(), nn.Linear(hidden, dim))

    def forward(self, x):
        return x + self.net(x)


def _load_clip_adapter():
    if not CKPT_PATH.exists():
        return None
    head = ProjectionHead()
    head.load_state_dict(torch.load(CKPT_PATH, map_location="cpu"))
    head.eval()
    return head


class QueryAdapter:
    """어댑터 적용된 CLIP 쿼리 임베딩 함수. 재학습(worker/retrain.py)으로 배포된 새 어댑터로
    실행 중 교체됨(worker/main.py의 sync_adapter) -- version None = 이미지에 들어있는 기본 체크포인트."""

    def __init__(self, clip_embed, head):
        self.clip_embed, self.head, self.version = clip_embed, head, None

    @torch.no_grad()
    def __call__(self, image):
        raw = self.clip_embed(image)
        if self.head is None:
            return raw
        return self.head(torch.tensor(raw, dtype=torch.float32).unsqueeze(0))[0].numpy()


def load_models(settings: Settings):
    """PiDiNet/CLIP/DINOv3를 filelock으로 감싸서 로드.
    (model, clip_embed_fn, dinov3_embed_fn, clip_embed_query_fn) 반환.

    analysis/pipeline.py의 기존 로더를 그대로 재사용한다(중복 구현 안 함) --
    분석 스크립트에서 이미 검증된 로직이라 워커에서도 똑같이 써야 함.

    clip_embed_query_fn은 어댑터가 적용된 버전 -- 손그림 검색(process_sketch_search)의
    쿼리 임베딩에만 써야 함. 어댑터는 비대칭 설계(카탈로그 쪽은 원본 그대로, 쿼리 쪽만 보정)라
    상품 등록(process_product_ingest)에는 절대 쓰면 안 됨 -- 그쪽은 항상 clip_embed(원본)를 씀.
    """
    lock_path = Path(settings.model_cache_dir) / ".model-loader.lock"
    with FileLock(str(lock_path), timeout=600):
        from pidinet_sketch import load_pidinet
        from pipeline import clip_embed, dinov3_embed

        pidinet_model = load_pidinet()
        adapter = _load_clip_adapter()

    return pidinet_model, clip_embed, dinov3_embed, QueryAdapter(clip_embed, adapter)
