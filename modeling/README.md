# 타슈 모델 학습

실제 1차 실행 결과는 `runs/first_run/RESULTS.md`를 먼저 확인한다.

프로젝트 루트에서 실행:

```sh
.venv-model/bin/python modeling/stock_features.py
.venv-model/bin/python modeling/trip_features.py
OPENBLAS_NUM_THREADS=4 OMP_NUM_THREADS=4 .venv-model/bin/python modeling/train_models.py
.venv-model/bin/python modeling/evaluate_run.py
```

처음 환경을 만드는 경우 Python3.13 가상환경을 만들고 `modeling/requirements.lock.txt`를 설치한다. 각 목표 폴더에 학습 후보 및 선택 모델이 joblib로 저장된다. 외부에서 받은 신뢰할 수 없는 joblib/pickle은 로드하지 않는다.

이미 저장된 모델 예측 예시:

```sh
.venv-model/bin/python modeling/predict_saved.py --model modeling/runs/first_run/y_stock30/selected.joblib --features modeling/data/stock_features.parquet --output modeling/runs/first_run/stock30_predictions.parquet
```

스냅샷은 약3일로 기능 검증 수준이다. 이용량 모델은 완료 이력에 기초한 오프라인 실험이며 실시간 입력 확보 전 운영 모델로 간주하지 않는다.
