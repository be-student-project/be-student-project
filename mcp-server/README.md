# MCP Server

This directory contains the Model Context Protocol (MCP) server implementation. The MCP server acts as a bridge between the Large Language Model (LLM) and the application data, allowing the LLM to access real-time status, historical data, and database schemas.

## Overview

The MCP server exposes tools that the LLM can call to retrieve information. It is designed to facilitate context-aware responses from the AI assistant.

## Features

- **Database Access**: Tools to query the system database for historical data and configuration.
- **Anomaly Explanation**: Logic to interpret and explain detected anomalies.
- **WebIQ Integration**: Interfaces for the WebIQ HMI integration (via `webiq-llm-mcp`).

## Usage

The MCP server is typically deployed as a container within the Docker Compose stack. It communicates with the `insight-backend` and other services.

## File Structure
 
 - `app/mcp_server.py`: Entry point for the FastMCP server.
 - `app/tools/`: Implementation of MCP tools (Database, Explanation, etc.).
 - `app/providers/`: Data providers for querying MySQL and other sources.
 - `app/database_manager.py`: Async database connection logic.
 - `models/`: GGUF model storage (mounted volume).
 
 ## Configuration
 
 The MCP server is configured via environment variables.
 
 > **[View Full Configuration](../CONFIGURATION.md#mcp-server)** for details.
 
 Key variables:
 - `MODEL`: Path to the GGUF model.
 - `PROFILE`: Performance profile (`cpu_only`, `gpu_accel`, `auto`).
 - `LOG_LEVEL`: Logging verbosity.
 
 ## Deployment
 
 See the root `docker-compose.yml` for deployment configurations.
