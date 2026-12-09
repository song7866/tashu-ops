"""Run a saved model against a feature parquet with the recorded schema."""
import argparse
from pathlib import Path
import joblib
import pandas as pd
from threadpoolctl import threadpool_limits
from train_models import predict_artifact


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',type=Path,required=True)
    parser.add_argument('--features',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    frame=pd.read_parquet(args.features)
    artifact=joblib.load(args.model)
    with threadpool_limits(limits=4):prediction=predict_artifact(artifact,frame)
    result=frame[['station_id','base_time']].copy()
    result['target']=artifact['target']
    result['prediction']=prediction
    args.output.parent.mkdir(parents=True,exist_ok=True)
    result.to_parquet(args.output,index=False)
    print('Saved',len(result),'predictions to',args.output)


if __name__=='__main__':main()
