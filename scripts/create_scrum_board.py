
import os
import argparse
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth
from dotenv import load_dotenv


# STEP 1 - Load .env file

ROOT_DIR = Path(__file__).resolve().parents[1]

load_dotenv(ROOT_DIR / ".env")


JIRA_BASE_URL = os.getenv(
    "JIRA_BASE_URL", ""
).rstrip("/")

JIRA_EMAIL = os.getenv("JIRA_EMAIL", "")
JIRA_API_TOKEN = os.getenv("JIRA_API_TOKEN", "")
JIRA_PROJECT_KEY = os.getenv("JIRA_PROJECT_KEY", "")


# STEP 2 - Check credentials

if not all([
    JIRA_BASE_URL,
    JIRA_EMAIL,
    JIRA_API_TOKEN,
    JIRA_PROJECT_KEY
]):
    raise ValueError(
        "Jira configuration is missing in .env"
    )


# STEP 3 - Jira authentication

auth = HTTPBasicAuth(
    JIRA_EMAIL,
    JIRA_API_TOKEN
)

headers = {
    "Accept": "application/json",
    "Content-Type": "application/json"
}


# STEP 4 - Common Jira API function

def jira_request(method, endpoint, data=None):

    response = requests.request(
        method=method,
        url=JIRA_BASE_URL + endpoint,
        auth=auth,
        headers=headers,
        json=data,
        timeout=30
    )

    if not response.ok:

        print("Jira API Error:", response.status_code)
        print("Details:", response.text[:1000])

        response.raise_for_status()

    if response.content:
        return response.json()

    return {}


# STEP 5 - Test Jira connection

def test_connection():

    user = jira_request(
        "GET",
        "/rest/api/3/myself"
    )

    print("Jira connection successful!")
    print("Logged in as:", user["displayName"])

    project = jira_request(
        "GET",
        f"/rest/api/3/project/{JIRA_PROJECT_KEY}"
    )

    print("Project verified!")
    print("Project name:", project["name"])
    print("Project key:", project["key"])


# STEP 6 - Create filter using REST API v3


def create_filter():

    filter_name = "AI Product Manager Scrum Filter"

    # First check existing Jira filters
    existing_filters = jira_request(
        "GET",
        "/rest/api/3/filter/my"
    )

    for saved_filter in existing_filters:

        if saved_filter["name"] == filter_name:

            filter_id = saved_filter["id"]

            print("Filter already exists!")
            print("FILTER ID:", filter_id)
            print("JQL:", saved_filter.get("jql"))

            print("Copy FILTER ID into .env")
            return

    # Create a new filter only if not found
    filter_data = {
        "name": filter_name,
        "description": "Issues for Scrum Board",
        "jql": (
            f'project = "{JIRA_PROJECT_KEY}" '
            "ORDER BY Rank ASC"
        )
    }

    result = jira_request(
        "POST",
        "/rest/api/3/filter",
        filter_data
    )

    print("New Jira Filter created!")
    print("FILTER ID:", result["id"])
    print("Copy FILTER ID into .env")



# STEP 7 - Create Scrum Board using Agile REST API

def create_scrum_board():

    filter_id = os.getenv("JIRA_FILTER_ID", "")

    if not filter_id.isdigit():
        raise ValueError(
            "First add a valid JIRA_FILTER_ID in .env"
        )

    board_data = {
        "name": "PM Automation API Scrum Board",
        "type": "scrum",
        "filterId": int(filter_id),
        "location": {
            "type": "project",
            "projectKeyOrId": JIRA_PROJECT_KEY
        }
    }

    result = jira_request(
        "POST",
        "/rest/agile/1.0/board",
        board_data
    )

    print("Scrum Board created successfully!")
    print("BOARD ID:", result["id"])
    print("Board name:", result["name"])
    print("Board type:", result["type"])

    print(
        "Copy this ID into .env as JIRA_BOARD_ID"
    )


# STEP 8 - Verify Scrum Board

def verify_board():

    board_id = os.getenv("JIRA_BOARD_ID", "")

    if not board_id.isdigit():
        raise ValueError(
            "First add JIRA_BOARD_ID in .env"
        )

    board = jira_request(
        "GET",
        f"/rest/agile/1.0/board/{board_id}"
    )

    print("Board verified successfully!")
    print("Board ID:", board["id"])
    print("Board name:", board["name"])
    print("Board type:", board["type"])


# STEP 9 - Choose operation

parser = argparse.ArgumentParser()

parser.add_argument(
    "action",
    choices=["test", "filter", "board", "verify"]
)

args = parser.parse_args()

if args.action == "test":
    test_connection()

elif args.action == "filter":
    create_filter()

elif args.action == "board":
    create_scrum_board()

elif args.action == "verify":
    verify_board()
