"""Revenu median par departement + top 10 communes, depuis S3 (ou un miroir local)."""
import os

import pandas as pd
import pyarrow.dataset as ds

CENSUS_URI = os.environ.get("CENSUS_URI", "s3://mon-bucket/data/census/")
OUTPUT_URI = os.environ.get("OUTPUT_URI", "s3://mon-bucket/data/derived/")


def storage_options():
    if not CENSUS_URI.startswith("s3://"):
        return None
    return {"key": os.environ["AWS_ACCESS_KEY_ID"], "secret": os.environ["AWS_SECRET_ACCESS_KEY"],
            "client_kwargs": {"endpoint_url": "https://" + os.environ["AWS_S3_ENDPOINT"]}}


def main():
    if CENSUS_URI.startswith("s3://"):
        df = pd.read_parquet(CENSUS_URI, storage_options=storage_options())  # lecture en memoire
    else:
        df = ds.dataset(CENSUS_URI, format="parquet", partitioning="hive").to_table().to_pandas()
    med = df.groupby("departement")["revenu_disponible"].median().reset_index()
    top = df.nlargest(10, "population")[["commune", "departement", "population"]]
    os.makedirs(OUTPUT_URI, exist_ok=True) if not OUTPUT_URI.startswith("s3://") else None
    med.to_parquet(OUTPUT_URI.rstrip("/") + "/revenu_median_departement.parquet", index=False,
                   storage_options=storage_options())
    top.to_parquet(OUTPUT_URI.rstrip("/") + "/top10_communes.parquet", index=False,
                   storage_options=storage_options())


if __name__ == "__main__":
    main()
