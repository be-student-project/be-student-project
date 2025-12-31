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

See the root `docker-compose.yml` for deployment configurations.
