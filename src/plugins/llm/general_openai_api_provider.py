from ..llm.api_provider import *
from openai import AsyncOpenAI
import asyncio
import json
import os
import aiohttp
import glob


class GeneralOpenaiApiProvider(ApiProvider):
    @staticmethod
    def get_all_names() -> list[str]:
        return [
            os.path.basename(f).replace(".yaml", "")
            for f in glob.glob(osp.join(CONFIG_DIR, "llm", "providers", "general_openai", "*.yaml"))
        ]

    def __init__(self, name: str):
        super().__init__(name=name, code="")
        self.config = Config(f'llm.providers.general_openai.{name}')
        self.code = self.config.get('code')

    def get_client(self) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=self.get_api_key(),
            base_url=self.get_base_url(),
        )
        
    async def sync_quota(self):
        return None
