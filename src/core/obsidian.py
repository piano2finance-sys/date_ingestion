import os
from pathlib import Path
from typing import Dict, Any
import yaml

class ObsidianVault:
    def __init__(self, base_path: str = "/Users/trade/Documents/Obsidian Vault"):
        self.base_path = Path(base_path)
        self.setup_directories()

    def setup_directories(self):
        """Ensure all required directories exist in the vault."""
        dirs = ['raw', 'evidence', 'companies', 'master', 'features', 'system']
        for d in dirs:
            (self.base_path / d).mkdir(parents=True, exist_ok=True)

    def write_evidence(self, filename: str, frontmatter: Dict[str, Any], content: str) -> None:
        """Write a markdown file with YAML frontmatter to the evidence directory."""
        filepath = self.base_path / "evidence" / filename
        
        # Format the markdown document
        doc = "---\n"
        doc += yaml.dump(frontmatter, sort_keys=False)
        doc += "---\n\n"
        doc += content
        
        with open(filepath, 'w') as f:
            f.write(doc)
            
    def write_company_summary(self, ticker: str, frontmatter: Dict[str, Any], content: str) -> None:
        """Write a per-ticker summary to the companies directory."""
        filepath = self.base_path / "companies" / f"{ticker}.md"
        
        doc = "---\n"
        doc += yaml.dump(frontmatter, sort_keys=False)
        doc += "---\n\n"
        doc += content
        
        with open(filepath, 'w') as f:
            f.write(doc)
