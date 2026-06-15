import json
from pymongo import MongoClient

DB_NAME = "verifypro"
FILE_PATH = "/home/mayank/Downloads/verifypro_db_export (1).json"

client = MongoClient("mongodb://localhost:27017/")
db = client[DB_NAME]

with open(FILE_PATH) as f:
    data = json.load(f)

for collection_name, records in data.items():
    if not records:
        print(f"  {collection_name}: skipped (empty)")
        continue
    col = db[collection_name]
    col.drop()
    result = col.insert_many(records)
    print(f"  {collection_name}: inserted {len(result.inserted_ids)} records")

print(f"\nDone. Database: '{DB_NAME}'")
client.close()
