import os
import html
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import List, Dict, Tuple, Optional
import requests

from title import get_titles

@dataclass
class Comment:
    post_url: str
    discussion_url: str
    author: str
    comment_url: str

@dataclass
class AuthorInfo:
    name: Optional[str]
    url: str

class ConfigurationError(Exception):
    """Raised when there's an issue with the configuration."""

class APIError(Exception):
    """Raised when there's an issue with the API request."""

class GitHubAPI:
    GRAPHQL_URL = 'https://api.github.com/graphql'

    def __init__(self, token: Optional[str] = None):
        self.token = token or self._get_token_from_env()
        self.headers = {'Authorization': f'token {self.token}'}

    @staticmethod
    def _get_token_from_env() -> str:
        try:
            return os.environ["TOKEN"]
        except KeyError:
            raise ConfigurationError('GitHub token not available in environment variables')

    def post_query(self, query: str) -> Dict:
        try:
            response = requests.post(self.GRAPHQL_URL, json={'query': query}, headers=self.headers)
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as e:
            raise APIError(f"Failed to query GitHub API: {str(e)}")
        except ValueError as e:
            raise APIError(f"GitHub API returned invalid JSON: {str(e)}")

        if not isinstance(payload, dict):
            raise APIError("GitHub API returned an unexpected response")
        if payload.get("errors"):
            messages = "; ".join(
                error.get("message", "Unknown GraphQL error")
                if isinstance(error, dict)
                else str(error)
                for error in payload["errors"]
            )
            raise APIError(f"GitHub GraphQL error: {messages}")
        if "data" not in payload:
            raise APIError("GitHub API response did not contain data")
        return payload

class GitHubCommentsExtractor:
    def __init__(self, website_url: str, query_path: str, token: Optional[str] = None):
        self.api = GitHubAPI(token)
        self.website_url = website_url
        self.query_path = query_path

    def _load_query(self, filename: str) -> str:
        try:
            return Path(filename).read_text()
        except FileNotFoundError:
            raise ConfigurationError(f"Query file not found: {filename}")

    def _generate_user_query(self, authors: List[str]) -> str:
        query_parts = [f'''
        user{i}: user(login:"{author}") {{
            name
            url
            login
        }}''' for i, author in enumerate(authors)]
        
        return "query get_user {" + "".join(query_parts) + "\n}"

    def fetch_discussions(self) -> Dict:
        discussions_query = self._load_query(self.query_path)
        return self.api.post_query(discussions_query)

    def extract_comments(self, data: Dict) -> Tuple[List[Comment], List[str]]:
        all_comments = []
        authors = []
        seen_authors = set()

        repository = data.get("data", {}).get("repository")
        if not isinstance(repository, dict):
            return all_comments, list(authors)
        discussions = repository.get("discussions")
        if not isinstance(discussions, dict):
            return all_comments, list(authors)

        for discussion in discussions.get("nodes") or []:
            if not isinstance(discussion, dict):
                continue
            comments = discussion.get("comments") or {}
            if comments.get("totalCount", 0) <= 0:
                continue
            for comment in comments.get("nodes") or []:
                if not isinstance(comment, dict):
                    continue
                author = comment.get("author")
                if not isinstance(author, dict) or not author.get("login"):
                    continue
                post_url = f"{self.website_url.rstrip('/')}/{discussion.get('title', '').strip('/')}"
                comment_info = Comment(
                    post_url=post_url,
                    discussion_url=comment.get("discussionUrl") or discussion.get("url", ""),
                    author=author["login"],
                    comment_url=comment.get("url", "")
                )
                all_comments.append(comment_info)
                if author["login"] not in seen_authors:
                    seen_authors.add(author["login"])
                    authors.append(author["login"])
        
        return all_comments, authors

    def fetch_author_info(self, authors: List[str]) -> Dict[str, AuthorInfo]:
        if not authors:
            return {}
        user_query = self._generate_user_query(authors)
        author_data = self.api.post_query(user_query).get("data") or {}
        result = {}
        for author in author_data.values():
            if not isinstance(author, dict) or not author.get("login"):
                continue
            result[author["login"]] = AuthorInfo(
                name=author.get("name"),
                url=author.get("url") or f"https://github.com/{author['login']}"
            )
        return result

    @staticmethod
    def generate_html_content(comments: List[Comment], url_titles: List[Tuple[str, str]], author_info: Dict[str, AuthorInfo]) -> str:
        html_content = """
    <div class="latest-comments">
    <div class="comments-title">آخرین دیدگاه‌ها</div>
    """
        for comment, (url, title) in zip(comments, url_titles):
            author_info_item = author_info.get(
                comment.author,
                AuthorInfo(name=comment.author, url=f"https://github.com/{comment.author}")
            )
            name = author_info_item.name or comment.author
            post_title = title.split('|')[0]
            name = html.escape(str(name))
            post_title = html.escape(str(post_title))
            author_url = html.escape(author_info_item.url, quote=True)
            post_url = html.escape(comment.post_url, quote=True)
            
            html_content += f"""
    <div class="comment-item">
    <a href="{author_url}">{name}</a>
     در 
    <a href="{post_url}">{post_title}</a>
    </div>"""
        
        html_content += "</div>"
        return html_content

    def run(self) -> None:
        discussions_data = self.fetch_discussions()
        comments, authors = self.extract_comments(discussions_data)
        author_info = self.fetch_author_info(authors)
        
        urls = [comment.post_url for comment in comments]
        url_titles = get_titles(urls=urls)
        
        html_content = self.generate_html_content(comments, url_titles, author_info)
        Path('comments.html').write_text(html_content)
        
        self.print_results(comments, url_titles, author_info)

    @staticmethod
    def print_results(comments: List[Comment], url_titles: List[Tuple[str, str]], author_info: Dict[str, AuthorInfo]) -> None:
        for comment, (url, title) in zip(comments, url_titles):
            author_info_item = author_info.get(
                comment.author,
                AuthorInfo(name=comment.author, url=f"https://github.com/{comment.author}")
            )
            name = author_info_item.name or comment.author
            post_title = title.split('|')[0]
            
            print(f"Post_url: {comment.post_url}")
            print(f"Post title: {post_title}")
            print(f"Discussion URL: {comment.discussion_url}")
            print(f"Author URL: {author_info_item.url}")
            print(f"Author Name: {name}")
            print(f"Comment URL: {comment.comment_url}")
            print()

if __name__ == "__main__":
    try:
        extractor = GitHubCommentsExtractor(
            website_url="https://aprd.ir/",
            query_path='discussion.query'
        )
        extractor.run()
    except (ConfigurationError, APIError) as e:
        print(f"Error: {str(e)}")
        sys.exit(1)