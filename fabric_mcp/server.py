import matplotlib
matplotlib.use('Agg') # Non-interactive backend
import matplotlib.pyplot as plt
from fastmcp import FastMCP
import pandas as pd
from azure.identity import DefaultAzureCredential
from azure.core.exceptions import ClientAuthenticationError
from graphql import build_client_schema, print_schema
from tabulate import tabulate
import requests
import json
import os
import sys

# Initialize MCP Server
mcp = FastMCP("Fabric GraphQL Interface")

# CONFIGURATION
# These are expected to be passed via the "env" section in your Gemini configuration
FABRIC_ENDPOINT = os.getenv("FABRIC_GRAPHQL_ENDPOINT")
FABRIC_TOKEN = os.getenv("FABRIC_TOKEN")
DOCS_PATH = os.getenv("FABRIC_DOCS_PATH", "./docs")

def get_headers():
    """Resolves headers for the request, handling auth."""
    headers = {
        "Content-Type": "application/json"
    }
    
    if FABRIC_TOKEN:
        # Direct token provided
        headers["Authorization"] = f"Bearer {FABRIC_TOKEN}"
    else:
        # Fallback to Azure Identity (Env vars: AZURE_CLIENT_ID, etc. or az login)
        try:
            credential = DefaultAzureCredential()
            # Scope for Fabric/PowerBI
            token_obj = credential.get_token("https://analysis.windows.net/powerbi/api/.default")
            headers["Authorization"] = f"Bearer {token_obj.token}"
        except Exception as e:
            raise RuntimeError(f"Authentication failed. No FABRIC_TOKEN provided and Azure Auth failed: {e}")
            
    return headers

def parse_data_to_df(data_json: str) -> pd.DataFrame:
    """Helper to convert GraphQL JSON response to a DataFrame."""
    try:
        data = json.loads(data_json)
    except (json.JSONDecodeError, TypeError):
        return pd.DataFrame()

    # Case 1: The JSON is already a flat list of objects
    if isinstance(data, list):
        return pd.DataFrame(data)

    # Case 2: Standard GraphQL structure {"data": ...} or a generic dict
    if isinstance(data, dict):
        # Check for standard "data" wrapper, otherwise look at the dict itself
        root = data.get("data", data)
        
        if root is None:
            return pd.DataFrame()

        # If the root (or 'data' value) is the list we want
        if isinstance(root, list):
            return pd.DataFrame(root)

        # If the root is a dictionary (e.g., {"data": {"items": [...]}}), 
        # find the first value that is a list.
        if isinstance(root, dict):
            for value in root.values():
                if isinstance(value, list):
                    return pd.DataFrame(value)
            
            # If no list found yet, check one level deeper in nested dicts
            for value in root.values():
                if isinstance(value, dict):
                    for sub_value in value.values():
                        if isinstance(sub_value, list):
                            return pd.DataFrame(sub_value)

    return pd.DataFrame()

@mcp.tool()
def test_connection() -> str:
    """
    Tests the connection to the Fabric GraphQL endpoint by sending a simple introspection query.
    """
    if not FABRIC_ENDPOINT:
        return "Configuration Error: FABRIC_GRAPHQL_ENDPOINT environment variable is missing."

    query = """
    query {
      __schema {
        types {
          name
        }
      }
    }
    """
    
    try:
        headers = get_headers()
        response = requests.post(FABRIC_ENDPOINT, json={"query": query}, headers=headers)
        
        if response.status_code == 200:
            return "Connection Successful! Successfully queried the GraphQL schema."
        else:
            return f"Connection Failed. Status: {response.status_code}. Response: {response.text}"
    except Exception as e:
        return f"Connection Error: {str(e)}"

@mcp.tool()
def get_schema_context(refresh: bool = False) -> str:
    """
    Retrieves the GraphQL schema and any documentation to understand the data model.
    
    Args:
        refresh: If True, forces a live fetch of the schema from the endpoint (introspection).
                 If False (default), tries to read a cached 'schema.graphql' file first.
    
    Returns:
        A string containing the GraphQL Schema Definition Language (SDL) plus any local Markdown docs.
    """
    if not FABRIC_ENDPOINT:
        return "Configuration Error: FABRIC_GRAPHQL_ENDPOINT environment variable is missing."

    schema_file = os.path.join(DOCS_PATH, "schema.graphql")
    os.makedirs(DOCS_PATH, exist_ok=True)
    
    schema_content = ""

    # 1. Resolve Schema (Cache vs Live)
    if not refresh and os.path.exists(schema_file):
        try:
            with open(schema_file, "r", encoding="utf-8") as f:
                schema_content = f"--- Cached GraphQL Schema ({schema_file}) ---\n{f.read()}\n\n"
        except Exception as e:
            schema_content = f"Error reading cached schema: {e}\n\n"
    else:
        # Live Introspection
        introspection_query = """
        query IntrospectionQuery {
          __schema {
            queryType { name }
            mutationType { name }
            subscriptionType { name }
            types { ...FullType }
            directives { name description locations args { ...InputValue } }
          }
        }
        fragment FullType on __Type {
          kind name description
          fields(includeDeprecated: true) {
            name description args { ...InputValue } type { ...TypeRef } isDeprecated deprecationReason
          }
          inputFields { ...InputValue }
          interfaces { ...TypeRef }
          enumValues(includeDeprecated: true) { name description isDeprecated deprecationReason }
          possibleTypes { ...TypeRef }
        }
        fragment InputValue on __InputValue { name description type { ...TypeRef } defaultValue }
        fragment TypeRef on __Type {
          kind name ofType { kind name ofType { kind name ofType { kind name ofType { kind name ofType { kind name ofType { kind name ofType { kind name } } } } } } }
        }
        """
        try:
            headers = get_headers()
            response = requests.post(FABRIC_ENDPOINT, json={"query": introspection_query}, headers=headers)
            
            if response.status_code == 200:
                result = response.json()
                if "errors" in result:
                    err_msg = json.dumps(result['errors'])
                    if "HC0046" in err_msg or "Introspection is not allowed" in err_msg:
                        return (
                            f"⚠️ Introspection Blocked by Fabric (Error HC0046).\n\n"
                            f"Please enable Introspection in Fabric Portal or save schema manually to '{schema_file}'."
                        )
                    schema_content = f"GraphQL Error during introspection: {err_msg}\n\n"
                elif "data" in result:
                    client_schema = build_client_schema(result["data"])
                    sdl_string = print_schema(client_schema)
                    with open(schema_file, "w", encoding="utf-8") as f:
                        f.write(sdl_string)
                    schema_content = f"--- Live Fetched GraphQL Schema ---\n{sdl_string}\n\n"
                else:
                    schema_content = f"Invalid introspection response: {json.dumps(result)}\n\n"
            else:
                schema_content = f"Failed to fetch schema. Status: {response.status_code}\n{response.text}\n\n"
        except Exception as e:
            schema_content = f"Error fetching schema: {str(e)}\n\n"

    # 2. Append Markdown Documentation
    docs_content = ""
    if os.path.exists(DOCS_PATH):
        for root, _, files in os.walk(DOCS_PATH):
            for file in files:
                if file.endswith(".md"):
                    try:
                        with open(os.path.join(root, file), "r", encoding="utf-8") as f:
                            docs_content += f"--- Documentation: {file} ---\n{f.read()}\n\n"
                    except Exception:
                        pass # Ignore read errors for docs

    return schema_content + docs_content

@mcp.tool()
def execute_fabric_query(query: str) -> str:
    """
    Executes a GraphQL query against the Microsoft Fabric endpoint.
    Returns the JSON response as a string.
    """
    if not FABRIC_ENDPOINT:
        return "Configuration Error: FABRIC_GRAPHQL_ENDPOINT environment variable is missing."

    try:
        headers = get_headers()
        response = requests.post(FABRIC_ENDPOINT, json={"query": query}, headers=headers)
        
        if response.status_code == 200:
            return json.dumps(response.json(), indent=2)
        else:
            return f"Error {response.status_code}: {response.text}"
    except Exception as e:
        return f"Execution Error: {str(e)}"

@mcp.tool()
def generate_csv_report(data_json: str, filename: str = "report.csv") -> str:
    """
    Converts a JSON data string into a CSV file.
    """
    try:
        df = parse_data_to_df(data_json)
        if not df.empty:
            output_path = os.path.join(os.getcwd(), filename)
            df.to_csv(output_path, index=False)
            return f"Report saved successfully to {output_path}"
        else:
            return "Could not find valid data to convert to CSV."
    except Exception as e:
        return f"Failed to generate report: {str(e)}"

@mcp.tool()
def generate_excel_report(data_json: str, filename: str = "report.xlsx") -> str:
    """
    Converts a JSON data string into an Excel (.xlsx) file.
    """
    try:
        df = parse_data_to_df(data_json)
        if not df.empty:
            if not filename.endswith(".xlsx"):
                filename += ".xlsx"
            output_path = os.path.join(os.getcwd(), filename)
            df.to_excel(output_path, index=False)
            return f"Excel report saved successfully to {output_path}"
        else:
            return "Could not find valid data to convert to Excel."
    except Exception as e:
        return f"Failed to generate Excel report: {str(e)}"

@mcp.tool()
def generate_markdown_table(data_json: str, max_rows: int = 20) -> str:
    """
    Converts a JSON data string into a formatted Markdown table for display in chat.
    
    Args:
        data_json: The query result JSON.
        max_rows: Maximum number of rows to display (default 20).
    """
    try:
        df = parse_data_to_df(data_json)
        if not df.empty:
            # Limit rows for chat readability
            display_df = df.head(max_rows)
            table = tabulate(display_df, headers='keys', tablefmt='github', showindex=False)
            
            suffix = ""
            if len(df) > max_rows:
                suffix = f"\n\n*Note: Showing first {max_rows} of {len(df)} rows.*"
                
            return f"### Query Results\n\n{table}{suffix}"
        else:
            return "Could not find valid data to display as a table."
    except Exception as e:
        return f"Failed to generate table: {str(e)}"

@mcp.tool()
def visualize_data(data_json: str, chart_type: str, x_column: str, y_column: str, filename: str = "chart.png") -> str:
    """
    Creates a visual chart from the data.
    
    Args:
        data_json: The query result JSON.
        chart_type: 'bar', 'line', 'scatter', or 'pie'.
        x_column: Name of the column for the X-axis (or labels for pie).
        y_column: Name of the column for the Y-axis (values).
        filename: Output filename (should end in .png).
    """
    try:
        df = parse_data_to_df(data_json)
        if df.empty:
            return "No data available to visualize."
            
        if x_column not in df.columns or y_column not in df.columns:
            return f"Columns not found. Available columns: {list(df.columns)}"

        plt.figure(figsize=(10, 6))
        
        # Ensure numeric for Y
        df[y_column] = pd.to_numeric(df[y_column], errors='coerce')
        df = df.dropna(subset=[y_column])

        if chart_type == 'bar':
            plt.bar(df[x_column], df[y_column])
        elif chart_type == 'line':
            plt.plot(df[x_column], df[y_column], marker='o')
        elif chart_type == 'scatter':
            plt.scatter(df[x_column], df[y_column])
        elif chart_type == 'pie':
            plt.pie(df[y_column], labels=df[x_column], autopct='%1.1f%%')
        else:
            return f"Unsupported chart type: {chart_type}"

        plt.title(f"{y_column} by {x_column}")
        plt.xlabel(x_column)
        plt.ylabel(y_column)
        plt.xticks(rotation=45)
        plt.tight_layout()
        
        output_path = os.path.join(os.getcwd(), filename)
        plt.savefig(output_path)
        plt.close()
        
        return f"Chart saved to {output_path}"
    except Exception as e:
        plt.close()
        return f"Visualization failed: {str(e)}"

if __name__ == "__main__":
    mcp.run()
