# Running on AWS

This project runs locally by default. The notes below describe how I would deploy the same containers on AWS when a shared environment is needed. Nothing here has been deployed for this demonstration, and no AWS account is required to run the project locally.

## Compute

The backend and frontend images from the Dockerfiles run unchanged on Amazon ECS with Fargate or on AWS App Runner. The backend health endpoint drives the load balancer health check, and the frontend is a static build served by nginx.

## Model access

Setting `MODEL_PROVIDER=bedrock` switches synthesis to Amazon Bedrock through the Strands Agents SDK. The task role needs permission to invoke the chosen model in the chosen region, and model access must be enabled for the account first. Credentials come from the task role through the standard AWS credential chain. They are never stored in the repository or in an environment file.

## Data

SQLite and the local vector store suit a single demonstration instance. A shared deployment would move case data to Amazon RDS for PostgreSQL, documents to Amazon S3 with versioning and encryption, and embeddings to a managed vector store. Audit records would move to append only storage so that history cannot be rewritten quietly.

## Security notes

Replace the demo API keys before any shared deployment and put real identity in front of the API. Keep the approval gate in place. The agent prepares a case and a person decides it, in every environment.
