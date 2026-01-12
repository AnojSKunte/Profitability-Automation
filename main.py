from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from typing import List
import os
import shutil
from datetime import datetime
import pandas as pd
import json
from pathlib import Path

# Import the processing logic
from processing_logic import process_profitability_data

app = FastAPI(title="Marketplace Profitability Processor")

# Enable CORS for frontend communication
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Directory structure
BASE_DIR = Path(__file__).parent / "data"
HISTORICAL_DIR = BASE_DIR / "historical"
CURRENT_DIR = BASE_DIR / "current"
OUTPUT_DIR = BASE_DIR / "outputs"
METADATA_FILE = BASE_DIR / "metadata.json"

# Create directories
for directory in [BASE_DIR, HISTORICAL_DIR, CURRENT_DIR, OUTPUT_DIR]:
    directory.mkdir(parents=True, exist_ok=True)


def load_metadata():
    """Load metadata about historical data"""
    if METADATA_FILE.exists():
        with open(METADATA_FILE, 'r') as f:
            return json.load(f)
    return {"has_data": False, "last_upload": None}


def save_metadata(data):
    """Save metadata"""
    with open(METADATA_FILE, 'w') as f:
        json.dump(data, f, indent=2)


@app.get("/status")
async def get_status():
    """Check if historical data exists"""
    metadata = load_metadata()
    return metadata


@app.post("/upload/historical")
async def upload_historical(files: List[UploadFile] = File(...)):
    """
    Upload and persist Apr-Sep historical data (4 files).
    Expected files: Invoice, Bill, Credit_Note, Vendor_Credits
    """
    if len(files) != 4:
        raise HTTPException(
            status_code=400,
            detail=f"Expected exactly 4 files, got {len(files)}. Upload: Invoice, Bill, Credit_Note, Vendor_Credits"
        )
    
    # Clear existing historical data
    shutil.rmtree(HISTORICAL_DIR,ignore_errors=True)
    HISTORICAL_DIR.mkdir(parents=True, exist_ok=True)
    
    saved_files = []
    
    for file in files:
        # Save file
        file_path = HISTORICAL_DIR / file.filename
        with open(file_path, "wb") as buffer:
            content = await file.read()
            buffer.write(content)
        saved_files.append(file.filename)
    
    # Update metadata
    metadata = {
        "has_data": True,
        "last_upload": datetime.now().isoformat(),
        "files": saved_files
    }
    save_metadata(metadata)
    
    return {
        "status": "success",
        "message": "Historical data uploaded successfully",
        "files": saved_files
    }


@app.post("/upload/current")
async def upload_current(files: List[UploadFile] = File(...)):
    print("FILES RECEIVED:", files)
    """
    Upload Oct-Current data (5 files).
    Expected files: Invoice, Bill, Credit_Note, Vendor_Credits, NO_DNs
    """
    if len(files) != 5:
        raise HTTPException(
            status_code=400,
            detail=f"Expected exactly 5 files, got {len(files)}. Upload: Invoice, Bill, Credit_Note, Vendor_Credits, NO_DNs"
        )
    
    # Clear existing current data
    shutil.rmtree(CURRENT_DIR, ignore_errors=True)
    CURRENT_DIR.mkdir(parents=True, exist_ok=True)
    
    saved_files = []
    
    for file in files:
        file_path = CURRENT_DIR / file.filename
        with open(file_path, "wb") as buffer:
            content = await file.read()
            buffer.write(content)
        saved_files.append(file.filename)
    
    return {
        "status": "success",
        "message": "Current data uploaded successfully",
        "files": saved_files
    }


@app.post("/process")
async def process_data():
    """
    Process the profitability data using historical + current datasets.
    Calls your existing Python processing logic.
    """
    try:
        # Verify historical data exists
        metadata = load_metadata()
        if not metadata.get("has_data"):
            raise HTTPException(
                status_code=400,
                detail="Historical data not found. Please upload Apr-Sep data first."
            )
        
        # Clear previous outputs
        shutil.rmtree(OUTPUT_DIR, ignore_errors=True)
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        
        # Call the processing function
        output_files = process_profitability_data(
            historical_dir=str(HISTORICAL_DIR),
            current_dir=str(CURRENT_DIR),
            output_dir=str(OUTPUT_DIR)
        )
        
        return {
            "status": "success",
            "message": "Processing completed successfully",
            "outputs": output_files
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Processing failed: {str(e)}")


@app.get("/download/{filename}")
async def download_file(filename: str):
    """Download generated output files"""
    file_path = OUTPUT_DIR / filename
    
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    
    return FileResponse(
        path=file_path,
        filename=filename,
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)