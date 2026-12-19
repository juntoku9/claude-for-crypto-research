#!/usr/bin/env python3
"""Twitter/X Search Script for Crypto Research

Search Twitter for crypto sentiment, influencer opinions, and discussions.

Usage:
    python3 search_twitter.py "$SOL" --count 20
    python3 search_twitter.py "$ETH -is:retweet" --type Top
    python3 search_twitter.py --user VitalikButerin --count 10
"""

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import BaseModel

# Load .env
try:
    from dotenv import load_dotenv
    for env_path in [".env", "env.dev"]:
        if Path(env_path).exists():
            load_dotenv(env_path)
            break
except (ImportError, PermissionError, OSError):
    pass


class TweetAuthor(BaseModel):
    id: str
    userName: str
    name: str
    profilePicture: str | None = None
    followers: int = 0
    isBlueVerified: bool = False


class TweetData(BaseModel):
    id: str
    url: str
    text: str
    author: TweetAuthor
    likeCount: int = 0
    retweetCount: int = 0
    replyCount: int = 0
    viewCount: int = 0
    createdAt: str | None = None


class TwitterAPIClient:
    DEFAULT_TIMEOUT = 30.0
    BASE_URL = "https://api.twitterapi.io/twitter"
    
    def __init__(self, api_key: str | None = None):
        # Explicit constructor arguments are legacy keys and must stay on that host.
        blipbird_key = os.getenv("BLIPBIRD_API_KEY", "").strip() if api_key is None else ""
        self.api_key = api_key or blipbird_key or os.environ.get("TWITTER_API_KEY")
        self.base_url = "https://api.blipbird.com/twitter" if blipbird_key else self.BASE_URL
        if not self.api_key:
            raise ValueError(
                "Twitter API key not found. Set BLIPBIRD_API_KEY for live reads."
            )
    
    def _get_headers(self) -> dict[str, str]:
        return {"X-API-Key": self.api_key, "Content-Type": "application/json"}
    
    @staticmethod
    def _page(response: httpx.Response) -> dict:
        if response.status_code == 410 and response.request.url.host == "api.twitterapi.io":
            raise ValueError("TwitterAPI.io discontinued service (410). Configure BLIPBIRD_API_KEY.")
        response.raise_for_status()
        body = response.json()
        if body.get("error") or body.get("status") in ("error", "failed"):
            raise ValueError("X provider rejected the request")
        if isinstance(body.get("data"), dict):
            body = {**body["data"], **body}
        if not isinstance(body.get("tweets"), list):
            raise ValueError("Invalid X response: missing tweets")
        return body

    async def search_tweets(
        self, query: str, count: int = 10, query_type: str = "Latest"
    ) -> list[TweetData]:
        url = f"{self.base_url}/tweet/advanced_search"
        params = {"query": query, "queryType": query_type}
        if self.base_url == self.BASE_URL:
            params["count"] = count
        
        async with httpx.AsyncClient(timeout=self.DEFAULT_TIMEOUT) as client:
            response = await client.get(url, params=params, headers=self._get_headers())
            data = self._page(response)
            return [self._parse_tweet(t) for t in data["tweets"][:count] if t]
    
    async def get_user_tweets(
        self, username: str | None = None, user_id: str | None = None,
        count: int = 20, include_replies: bool = False
    ) -> list[TweetData]:
        if not username and not user_id:
            raise ValueError("Either username or user_id required")
        
        url = f"{self.base_url}/user/last_tweets"
        params = {"includeReplies": str(include_replies).lower()}
        if user_id:
            params["userId"] = user_id
        else:
            params["userName"] = username
        
        all_tweets = []
        seen_cursors = set()
        cursor = ""
        
        async with httpx.AsyncClient(timeout=self.DEFAULT_TIMEOUT) as client:
            while len(all_tweets) < count:
                if cursor:
                    params["cursor"] = cursor
                response = await client.get(url, params=params, headers=self._get_headers())
                data = self._page(response)
                tweets_data = data["tweets"]
                
                for t in tweets_data:
                    if len(all_tweets) >= count:
                        break
                    if t:
                        all_tweets.append(self._parse_tweet(t))
                
                cursor = data.get("next_cursor")
                if not tweets_data or not data.get("has_next_page"):
                    break
                if not isinstance(cursor, str) or not cursor.strip() or cursor in seen_cursors:
                    break
                seen_cursors.add(cursor)
        
        return all_tweets
    
    def _parse_tweet(self, tweet: dict) -> TweetData:
        author_data = tweet.get("author", {})
        author = TweetAuthor(
            id=author_data.get("id", ""),
            userName=author_data.get("userName", ""),
            name=author_data.get("name", ""),
            profilePicture=author_data.get("profilePicture"),
            followers=author_data.get("followers", 0),
            isBlueVerified=author_data.get("isBlueVerified", False),
        )
        return TweetData(
            id=tweet.get("id", ""),
            url=tweet.get("url", ""),
            text=tweet.get("text", ""),
            author=author,
            likeCount=tweet.get("likeCount", 0),
            retweetCount=tweet.get("retweetCount", 0),
            replyCount=tweet.get("replyCount", 0),
            viewCount=tweet.get("viewCount", 0),
            createdAt=tweet.get("createdAt"),
        )


def format_number(n: int) -> str:
    if n >= 1_000_000:
        return f"{n/1_000_000:.1f}M"
    elif n >= 1_000:
        return f"{n/1_000:.1f}K"
    return str(n)


def format_tweet(tweet: TweetData) -> str:
    verified = " ✓" if tweet.author.isBlueVerified else ""
    followers = format_number(tweet.author.followers)
    
    date_str = ""
    if tweet.createdAt:
        try:
            dt = datetime.fromisoformat(tweet.createdAt.replace("Z", "+00:00"))
            date_str = dt.strftime("%b %d, %Y %H:%M")
        except:
            date_str = tweet.createdAt
    
    return "\n".join([
        "━" * 60,
        f"@{tweet.author.userName} ({tweet.author.name}){verified}",
        f"Followers: {followers} | {date_str}",
        "",
        tweet.text,
        "",
        f"❤️ {format_number(tweet.likeCount)}  "
        f"🔁 {format_number(tweet.retweetCount)}  "
        f"💬 {format_number(tweet.replyCount)}  "
        f"👁️ {format_number(tweet.viewCount)}",
        tweet.url,
        "━" * 60,
    ])


async def main():
    parser = argparse.ArgumentParser(description="Search Twitter/X for crypto research")
    parser.add_argument("query", nargs="?", help="Search query (e.g., '$SOL', 'Arbitrum')")
    parser.add_argument("--user", "-u", help="Get tweets from username")
    parser.add_argument("--user-id", help="Get tweets from user ID")
    parser.add_argument("--count", "-c", type=int, default=10, help="Number of results")
    parser.add_argument("--type", "-t", choices=["Latest", "Top"], default="Latest")

    # Quality filters
    parser.add_argument("--min-likes", type=int, help="Minimum likes (min_faves)")
    parser.add_argument("--min-retweets", type=int, help="Minimum retweets")
    parser.add_argument("--min-replies", type=int, help="Minimum replies")
    parser.add_argument("--min-views", type=int, help="Minimum views (approximation)")

    # Content filters
    parser.add_argument("--lang", help="Language code (e.g., 'en', 'es', 'ja')")
    parser.add_argument("--no-retweets", action="store_true", help="Exclude retweets (-filter:nativeretweets)")
    parser.add_argument("--verified", action="store_true", help="Only verified users (filter:verified)")
    parser.add_argument("--has-media", action="store_true", help="Only tweets with media (filter:media)")
    parser.add_argument("--has-links", action="store_true", help="Only tweets with links (filter:links)")

    # Time filters
    parser.add_argument("--since", help="Start date (YYYY-MM-DD)")
    parser.add_argument("--until", help="End date (YYYY-MM-DD)")
    parser.add_argument("--within", help="Within time period (e.g., '7d', '24h', '30m')")

    parser.add_argument("--json", "-j", action="store_true", help="JSON output")
    parser.add_argument("--output", "-o", help="Save to file")

    args = parser.parse_args()
    
    if not args.query and not args.user and not args.user_id:
        parser.error("Either query, --user, or --user-id required")

    try:
        client = TwitterAPIClient()
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        print("\nSet BLIPBIRD_API_KEY: export BLIPBIRD_API_KEY='your-key'", file=sys.stderr)
        sys.exit(1)

    try:
        if args.user or args.user_id:
            tweets = await client.get_user_tweets(
                username=args.user, user_id=args.user_id, count=args.count
            )
            source = f"@{args.user}" if args.user else f"id:{args.user_id}"
        else:
            # Build enhanced query with operators
            query_parts = [args.query]

            # Quality filters
            if args.min_likes:
                query_parts.append(f"min_faves:{args.min_likes}")
            if args.min_retweets:
                query_parts.append(f"min_retweets:{args.min_retweets}")
            if args.min_replies:
                query_parts.append(f"min_replies:{args.min_replies}")

            # Content filters
            if args.lang:
                query_parts.append(f"lang:{args.lang}")
            if args.no_retweets:
                query_parts.append("-filter:nativeretweets")
            if args.verified:
                query_parts.append("filter:verified")
            if args.has_media:
                query_parts.append("filter:media")
            if args.has_links:
                query_parts.append("filter:links")

            # Time filters
            if args.since:
                query_parts.append(f"since:{args.since}")
            if args.until:
                query_parts.append(f"until:{args.until}")
            if args.within:
                query_parts.append(f"within_time:{args.within}")

            enhanced_query = " ".join(query_parts)

            tweets = await client.search_tweets(
                query=enhanced_query, count=args.count, query_type=args.type
            )
            source = f'"{enhanced_query}"'
        
        if args.json:
            output = json.dumps([t.model_dump() for t in tweets], indent=2, ensure_ascii=False)
        else:
            if not tweets:
                output = f"No tweets found for {source}"
            else:
                output = f"\n🐦 Found {len(tweets)} tweets for {source}\n"
                output += "\n".join(format_tweet(t) for t in tweets)
        
        if args.output:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(output)
            print(f"Saved {len(tweets)} tweets to {args.output}")
        else:
            print(output)
            
    except httpx.HTTPStatusError as e:
        print(f"API Error: {e.response.status_code}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
