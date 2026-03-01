from src.core.db import Database
from src.jobs.security_master import SecurityMasterJob
from src.jobs.x_collect import XCollectJob
from src.jobs.sec_sync import SecSyncJob
from src.jobs.sync_13f import Sync13FJob
from src.features.builder import FeatureBuilder

def main():
    print("--- Starting Sovereign Financial Intelligence Pipeline ---")
    db = Database()
    
    # 1. Run Security Master Setup (Idempotent)
    sm = SecurityMasterJob(db)
    sm.execute()
    
    # 2. Run X Collect (Simulates a 5 min heartbeat)
    x = XCollectJob(db)
    x.execute()
    
    # 3. Run SEC Sync (Simulates daily sync)
    sec = SecSyncJob(db)
    sec.execute()
    
    # 4. Run 13F Sync (Simulates quarterly/weekly sync)
    f13 = Sync13FJob(db)
    f13.execute()
    
    # 5. Run Feature Builder (Nightly)
    fb = FeatureBuilder(db)
    fb.execute()
    
    print("--- Pipeline Execution Complete ---")

if __name__ == "__main__":
    main()
