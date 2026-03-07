import os
from neo4j import GraphDatabase
from dotenv import load_dotenv

class Neo4jGraph:
    def __init__(self):
        # Load environment variables
        load_dotenv("/Users/trade/Documents/date_ingestion/.env")
        load_dotenv("/Users/trade/.openclaw/workspace/.env")

        self.uri = os.environ.get("NEO4J_URI", "neo4j://localhost:7687")
        self.username = os.environ.get("NEO4J_USERNAME", "neo4j")
        self.password = os.environ.get("NEO4J_PASSWORD", "123456789")

        self.driver = None

    def connect(self):
        if not self.driver:
            # We use driver strictly, let it handle pooling
            self.driver = GraphDatabase.driver(self.uri, auth=(self.username, self.password))
            # Verify connectivity
            self.driver.verify_connectivity()
        return self.driver

    def close(self):
        if self.driver:
            self.driver.close()
            self.driver = None

    def execute_write(self, query: str, parameters: dict = None):
        """Execute a write transaction"""
        self.connect()
        with self.driver.session() as session:
            return session.run(query, parameters or {}).data()
            
    def execute_read(self, query: str, parameters: dict = None):
        """Execute a read transaction"""
        self.connect()
        with self.driver.session() as session:
            return session.run(query, parameters or {}).data()

# Singleton instance
graph = Neo4jGraph()
