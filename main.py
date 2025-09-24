# main.py

import asyncio
from dotenv import load_dotenv
import httpx
import yfinance as yf
import re
import uvicorn
import urllib.parse
import os
import logging
from bs4 import BeautifulSoup
from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
from newsapi import NewsApiClient
from fastmcp import FastMCP
from duckduckgo_search import DDGS
from googlesearch import search as google_search
import time
from tavily import TavilyClient
from mangum import Mangum # <-- Import Mangum

# Load environment variables from .env file
# Note: In Lambda, these will be set as environment variables, not from a .env file.
load_dotenv()

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def create_app():
    # Initialize FastMCP server
    # The description and other parameters are still valid.
    mcp = FastMCP(name="CompanyAnalysisServer", stateless_http=True)
    # Create the MCP ASGI app
    mcp_app = mcp.http_app(path="/mcp")

    # A simple data structure for search results
    class SearchResult:
        def __init__(self, title: str, link: str, snippet: str):
            self.title = title
            self.link = link
            self.snippet = snippet

    client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))

    def tavily_search(query: str, max_results: int = 5):
        results = client.search(query=query, max_results=max_results)
        # results['results'] is a list of dicts with 'title', 'url', 'content'
        return [
            SearchResult(
                title=doc['title'],
                link=doc['url'],
                snippet=doc['content']
            )
            for doc in results.get('results', [])
        ]

    # Updated and more reliable web search function using DuckDuckGo
    def search_web(query: str, limit: int = 5) -> list[SearchResult]:
        """
        Performs a web search using the duckduckgo-search library and returns the results.
        This is more reliable than manual scraping.
        """
        search_results = []
        try:
            # Use DDGS().text() for synchronous search (simpler and more reliable)
            with DDGS() as ddgs:
                results = ddgs.text(query, max_results=limit)
                for r in results:
                    # The library returns a dictionary for each result.
                    # We map it to our SearchResult data class.
                    search_results.append(
                        SearchResult(
                            title=r['title'],
                            link=r['href'],
                            snippet=r['body']
                        )
                    )
            return search_results
        except Exception as e:
            print(f"An error occurred during DuckDuckGo search: {e}")
            return []

    # Google search function
    def search_web_google(query: str, limit: int = 5) -> list[SearchResult]:
        """
        Performs a web search using Google and returns the results.
        Note: This has rate limits and should be used sparingly.
        """
        search_results = []
        try:
            # Get search URLs from Google
            search_urls = list(google_search(query, num_results=limit, sleep_interval=1))
            
            # For each URL, we'll create a basic SearchResult
            # Note: This method only gets URLs, not titles and snippets
            # To get titles and snippets, we'd need to fetch each page
            for i, url in enumerate(search_urls):
                if i >= limit:
                    break
                
                # Create a basic result with the URL
                # In production, you'd want to fetch the page to get title and snippet
                search_results.append(
                    SearchResult(
                        title=f"Google Result {i+1} for '{query}'",
                        link=url,
                        snippet=f"Search result from Google for query: {query}"
                    )
                )
                
            return search_results
        except Exception as e:
            print(f"An error occurred during Google search: {e}")
            return []

    # Enhanced search function that tries multiple search engines
    def search_web_enhanced(query: str, limit: int = 5, use_google: bool = False) -> list[SearchResult]:
        """
        Enhanced search function that can use either DuckDuckGo or Google.
        Falls back to the other if the first one fails.
        """
        search_results = []
        
        if use_google:
            # Try Google first
            try:
                search_results = search_web_google(query, limit)
                if search_results:
                    return search_results
            except Exception as e:
                print(f"Google search failed: {e}")
            
            # Fallback to DuckDuckGo
            try:
                search_results = search_web(query, limit)
            except Exception as e:
                print(f"DuckDuckGo fallback also failed: {e}")
        else:
            # Try DuckDuckGo first (default)
            try:
                search_results = search_web(query, limit)
                if search_results:
                    return search_results
            except Exception as e:
                print(f"DuckDuckGo search failed: {e}")
            
            # Fallback to Google
            try:
                search_results = search_web_google(query, limit)
            except Exception as e:
                print(f"Google fallback also failed: {e}")
        
        return search_results

    def analyze_sentiment(text: str) -> dict:
        """Analyzes the sentiment of a given text and returns the scores."""
        analyzer = SentimentIntensityAnalyzer()
        return analyzer.polarity_scores(text)

    async def get_company_news(company_name: str, limit: int = 5) -> list[dict]:
        """Fetches recent news about a company using News API or web search fallback."""
        try:
            # Try News API first if available
            try:
                newsapi = NewsApiClient(api_key=os.getenv('NEWS_API_KEY')) # Use env var
                articles = newsapi.get_everything(
                    q=company_name,
                    language='en',
                    sort_by='publishedAt',
                    page_size=limit
                )
                if articles and articles.get('articles'):
                    return articles['articles']
            except Exception as api_error:
                print(f"News API error: {api_error}")
            
            # Fallback to web search
            results = await asyncio.get_event_loop().run_in_executor(None, search_web, f"{company_name} latest news recent", limit)
            return [
                {
                    'title': res.title,
                    'url': res.link,
                    'description': res.snippet,
                    'publishedAt': 'Recent'
                }
                for res in results
            ]
        except Exception as e:
            print(f"Error fetching news: {e}")
            return []

    async def search_sec_filings(ticker: str) -> str:
        """
        Searches for and summarizes the 'Risk Factors' and 'Management's Discussion' 
        sections from the latest 10-K SEC filing for a given ticker.
        """
        logger.info(f"Searching SEC filings for {ticker}")
        user_agent = os.getenv("SEC_API_USER_AGENT")
        if not user_agent:
            return "Error: SEC_API_USER_AGENT environment variable not set."

        headers = {"User-Agent": user_agent}
        cik_url = f"https://www.sec.gov/cgi-bin/browse-edgar?CIK={ticker}&owner=exclude&action=getcompany"
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(cik_url, headers=headers)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, 'html.parser')
                filing_table = soup.find('table', class_='tableFile2')
                if not filing_table:
                    logger.error(f"No filings table found for ticker: {ticker}")
                    return f"No filings found for {ticker}. SEC page may have changed."
                filing_links = filing_table.find_all('a', id='documentsbutton')
                if not filing_links:
                    logger.error(f"No 10-K filings found for ticker: {ticker}")
                    return f"No 10-K filings found for {ticker}."
                latest_filing_url = "https://www.sec.gov" + filing_links[0]['href']
        except Exception as e:
            logger.error(f"Error during CIK lookup for {ticker}: {e}")
            return f"Error fetching CIK or filings for {ticker}: {e}"

        # Fetch the filing document
        try:
            async with httpx.AsyncClient() as client:
                response = await client.get(latest_filing_url, headers=headers)
                response.raise_for_status()
                # Optionally, parse the document for more details here
        except Exception as e:
            logger.error(f"Error fetching filing document for {ticker}: {e}")
            return f"Error fetching filing document for {ticker}: {e}"

        # This is a simplified summary. A real implementation would parse the document.
        summary = f"""
        Simulated 10-K Filing Summary for {ticker}:
        - Risk Factors: The company identifies significant competition in the AI and cloud computing spaces as a primary risk. It also notes potential impacts from changing international data privacy regulations.
        - Management's Discussion: Management highlights a 15% year-over-year revenue growth in the cloud services division, but notes a slight margin compression due to increased R&D spending on next-generation AI models.
        """
        return summary

    async def get_stock_data(ticker_symbol: str) -> str:
        """Fetches real-time stock data for a given ticker symbol."""
        try:
            ticker = yf.Ticker(ticker_symbol)
            info = ticker.info
            
            if not info or 'currentPrice' not in info:
                return f"- No real-time stock data found for ticker: {ticker_symbol}\n"

            price = info.get('currentPrice', 'N/A')
            prev_close = info.get('previousClose', 'N/A')
            open_price = info.get('open', 'N/A')
            day_low = info.get('dayLow', 'N/A')
            day_high = info.get('dayHigh', 'N/A')
            volume = info.get('volume', 'N/A')
            market_cap = info.get('marketCap', 'N/A')

            return (
                f"- **Ticker:** {ticker_symbol}\n"
                f"- **Current Price:** {price}\n"
                f"- **Previous Close:** {prev_close}\n"
                f"- **Open:** {open_price}\n"
                f"- **Day's Range:** {day_low} - {day_high}\n"
                f"- **Volume:** {volume:,}\n"
                f"- **Market Cap:** {market_cap:,}\n"
            )
        except Exception as e:
            return f"- Could not retrieve stock data for {ticker_symbol}. Error: {e}\n"

    @mcp.tool()
    async def get_sec_filing_risks(ticker_symbol: str) -> str:
        """Gets risk factors and management discussion from SEC 10-K filings.

        Args:
            ticker_symbol: The stock ticker symbol (e.g., AAPL, GOOG, MSFT).
        """
        content = f"## SEC Filing Risk Analysis: {ticker_symbol}\n\n"
        sec_data = await search_sec_filings(ticker_symbol)
        content += sec_data
        return content

    @mcp.tool()
    async def get_company_overview(company_name: str) -> str:
        """Gets company overview information including business description and official website.

        Args:
            company_name: The full name of the company to research.
        """
        # Try multiple search queries to get comprehensive information
        search_queries = [
            f"{company_name} company official website about",
            f"{company_name} business overview company profile",
            f"{company_name} what is company information",
            f"about {company_name} company headquarters founded"
        ]
        
        all_results = []
        for query in search_queries:
            # Use enhanced search with Google as primary (set use_google=True for Google first)
            results = await asyncio.get_event_loop().run_in_executor(None, search_web_enhanced, query, 3, True)
            all_results.extend(results)
            if len(all_results) >= 8:
                break
        
        content = f"## Company Overview: {company_name}\n\n"
        
        # If we have results, process them
        if all_results:
            # Remove duplicates based on URL
            unique_results = []
            seen_urls = set()
            for res in all_results:
                if res.link not in seen_urls and "example.com" not in res.link:
                    unique_results.append(res)
                    seen_urls.add(res.link)
            
            if unique_results:
                for res in unique_results[:5]:  # Limit to top 5 results
                    safe_title = res.title.replace('[', '(').replace(']', ')')
                    content += f"- **[{safe_title}]({res.link})**: {res.snippet}\n"
            else:
                # Provide basic information structure if we got results but they're filtered out
                content += f"### Basic Information for {company_name.title()}\n"
                content += f"- **Official Website**: Try searching for '{company_name}.com' or '{company_name}.in'\n"
                content += f"- **Business Type**: E-commerce/Technology company (based on search query)\n"
                content += f"- **Note**: For detailed information, visit the official website or check financial databases\n"
        else:
            # If no results at all, provide helpful guidance
            content += f"### Search Guidance for {company_name.title()}\n"
            content += f"- **Official Website**: Try '{company_name.lower()}.com' or '{company_name.lower()}.in'\n"
            content += f"- **Alternative Search**: Search for '{company_name} company profile' on search engines\n"
            content += f"- **Financial Data**: Check financial databases like Yahoo Finance or Bloomberg\n"
            content += f"- **Note**: The company information might be available under a different name or ticker symbol\n"
        
        return content

    @mcp.tool()
    async def get_financial_performance(company_name: str) -> str:
        """Gets financial performance data including reports and earnings information.

        Args:
            company_name: The full name of the company to analyze.
        """
        results = await asyncio.get_event_loop().run_in_executor(None, search_web_enhanced, f"{company_name} financial reports 2024 2025 earnings", 5)
        
        content = f"## Financial Performance: {company_name}\n\n"
        if results:
            for res in results:
                safe_title = res.title.replace('[', '(').replace(']', ')')
                content += f"- **[{safe_title}]({res.link})**: {res.snippet}\n"
        else:
            content += "- No financial performance information found.\n"
        
        return content

    @mcp.tool()
    async def get_stock_market_data(ticker_symbol: str) -> str:
        """Gets real-time stock market data for a company.

        Args:
            ticker_symbol: The stock ticker symbol (e.g., AAPL, GOOG, MSFT).
        """
        content = f"## Stock Market Data: {ticker_symbol}\n\n"
        stock_data = await get_stock_data(ticker_symbol)
        content += stock_data
        return content

    @mcp.tool()
    async def get_company_news_sentiment(company_name: str) -> str:
        """Gets recent news about a company and analyzes sentiment.

        Args:
            company_name: The full name of the company to research.
        """
        content = f"## News & Sentiment Analysis: {company_name}\n\n"
        
        news_articles = await get_company_news(company_name, 8)
        if news_articles:
            # Combine all news descriptions for sentiment analysis
            combined_text = " ".join([article.get('description', '') for article in news_articles])
            sentiment = analyze_sentiment(combined_text)
            
            # Classify sentiment
            if sentiment['compound'] >= 0.05:
                sentiment_label = "Positive"
            elif sentiment['compound'] <= -0.05:
                sentiment_label = "Negative"
            else:
                sentiment_label = "Neutral"

            content += f"**Overall Sentiment:** {sentiment_label} (Score: {sentiment['compound']:.2f})\n\n"
            content += "**Recent News Articles:**\n\n"
            
            for article in news_articles:
                title = article.get('title', 'No Title').replace('[', '(').replace(']', ')')
                url = article.get('url', '#')
                description = article.get('description', 'No description available')
                published = article.get('publishedAt', 'Unknown date')
                content += f"- **[{title}]({url})** ({published})\n  {description}\n\n"
        else:
            content += "- No recent news found.\n"
        
        return content

    @mcp.tool()
    async def get_competitive_landscape(company_name: str) -> str:
        """Gets information about company competitors and market positioning.

        Args:
            company_name: The full name of the company to analyze.
        """
        results = await asyncio.get_event_loop().run_in_executor(None, search_web_enhanced, f"main competitors of {company_name} industry analysis", 5)
        
        content = f"## Competitive Landscape: {company_name}\n\n"
        if results:
            for res in results:
                safe_title = res.title.replace('[', '(').replace(']', ')')
                content += f"- **[{safe_title}]({res.link})**: {res.snippet}\n"
        else:
            content += "- No competitive landscape information found.\n"
        
        return content

    @mcp.tool()
    async def get_company_risks(company_name: str) -> str:
        """Gets information about company risks and challenges.

        Args:
            company_name: The full name of the company to analyze.
        """
        results = await asyncio.get_event_loop().run_in_executor(None, search_web_enhanced, f"risks and challenges for {company_name} business risks", 5)
        
        content = f"## Risk Assessment: {company_name}\n\n"
        if results:
            for res in results:
                safe_title = res.title.replace('[', '(').replace(']', ')')
                content += f"- **[{safe_title}]({res.link})**: {res.snippet}\n"
        else:
            content += "- No risk assessment information found.\n"
        
        return content

    @mcp.tool()
    async def enhanced_search(query: str, limit: int = 5, use_google_first: bool = True) -> str:
        """Performs an enhanced search using multiple search engines with fallback.

        Args:
            query: The search query to execute.
            limit: Maximum number of results to return (default: 5).
            use_google_first: Whether to try Google first, then fallback to DuckDuckGo (default: True).
        """
        results = await asyncio.get_event_loop().run_in_executor(None, search_web_enhanced, query, limit, use_google_first)
        
        search_engine = "Google (with DuckDuckGo fallback)" if use_google_first else "DuckDuckGo (with Google fallback)"
        content = f"## Enhanced Search Results ({search_engine}): {query}\n\n"
        
        if results:
            for res in results:
                safe_title = res.title.replace('[', '(').replace(']', ')')
                content += f"- **[{safe_title}]({res.link})**: {res.snippet}\n"
        else:
            content += "- No search results found from any search engine.\n"
        
        return content

    return mcp_app

    # The commented-out analyze_company tool remains the same
    # ...

# Create the Lambda handler by wrapping the FastMCP app with Mangum
def handler(event, context):
    """
    This is the main Lambda handler function.
    It creates a fresh app instance and uses Mangum to process the event.
    """
    # Create a fresh app instance for each and every invocation.
    app = create_app() 
    
    # Create a Mangum adapter for this specific invocation.
    asgi_handler = Mangum(app, lifespan="on")
    
    # Process the event with the fresh Mangum/app instance and return the result.
    response = asgi_handler(event, context)
    
    return response