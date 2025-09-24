
# FastMCP Server on AWS Lambda

This project demonstrates how to deploy a FastMCP (Model Context Protocol) server, built with FastAPI, to AWS Lambda using the Mangum adapter. It enables serverless, scalable, and cost-effective deployment of modern Python APIs.

## 🚀 Why AWS Lambda?
- **Serverless:** No server management, pay only for usage.
- **Scalable:** Handles spikes in traffic automatically.
- **Cost-effective:** Great for event-driven or infrequent workloads.


# Getting Started

## Prerequisites
- Python 3.9+
- AWS CLI configured
- AWS SAM CLI (for local build/deploy)

## Installation & Setup
1. **Clone the repository:**
	```sh
	git clone <your-repo-url>
	cd audit-mcp-lambda
	```
2. **Install dependencies:**
	```sh
	pip install -r requirements.txt
	```
3. **Set environment variables:**
	- Create a `.env` file or set variables in AWS Lambda console for API keys, etc.

## Project Structure
```
main.py
requirements.txt
template.yml  # AWS SAM template
```

## Key Files
- `main.py`: FastMCP server and Lambda handler
- `template.yml`: AWS SAM deployment template


# Build, Deploy, and Test

### 1. Build the Lambda package
```
sam build
```

### 2. Deploy to AWS
```
sam deploy --guided
```
Follow the prompts to set stack name, region, and environment variables.

### 3. Test the API
- After deployment, note the API Gateway endpoint from the output.
- Use `curl`, Postman, or a browser to access `/mcp` endpoints.

### 4. Local Testing
You can run locally with Uvicorn for development:
```
uvicorn main:create_app --factory --host 0.0.0.0 --port 8000
```


# Troubleshooting & Tips
- Ensure all dependencies are included in your deployment package.
- Use the Mangum adapter for ASGI compatibility.
- Set environment variables in Lambda or via SAM template.
- Monitor logs in AWS CloudWatch for debugging.
- For large dependencies, consider using Lambda Layers.

# Contribute
Contributions are welcome! Please open issues or submit pull requests to improve features, documentation, or deployment guides.


---
For more on creating good README files, see [Microsoft's guidelines](https://docs.microsoft.com/en-us/azure/devops/repos/git/create-a-readme?view=azure-devops).