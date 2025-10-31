using System;
using System.IO;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace Beijer.Ix.ChatClient
{
    /// <summary>
    /// SSE event from the chat stream
    /// </summary>
    public class SseEvent
    {
        public string Event { get; set; } = string.Empty;
        public string Data { get; set; } = string.Empty;
    }

    /// <summary>
    /// IX HMI friendly chat client with support for one-shot requests and SSE streaming
    /// </summary>
    public class ChatClient : IDisposable
    {
        private readonly HttpClient _httpClient;
        private readonly string _baseUrl;
        private bool _disposed = false;

        /// <summary>
        /// Initialize new ChatClient
        /// </summary>
        /// <param name="baseUrl">Base URL of the chat gateway (e.g., http://127.0.0.1:3000)</param>
        public ChatClient(string baseUrl)
        {
            _baseUrl = baseUrl?.TrimEnd('/') ?? throw new ArgumentNullException(nameof(baseUrl));
            _httpClient = new HttpClient();
            _httpClient.Timeout = TimeSpan.FromMinutes(5); // Long timeout for LLM calls
        }

        /// <summary>
        /// Send a prompt and get back the final answer
        /// </summary>
        /// <param name="prompt">The prompt to send</param>
        /// <param name="temperature">Optional temperature for response randomness</param>
        /// <param name="cancellationToken">Cancellation token</param>
        /// <returns>The final answer from the assistant</returns>
        public async Task<string> AskOnceAsync(string prompt, CancellationToken cancellationToken = default)
        {
            if (string.IsNullOrEmpty(prompt))
                throw new ArgumentException("Prompt cannot be null or empty", nameof(prompt));

            var requestBody = new
            {
                messages = new[] 
                { 
                    new { role = "user", content = prompt } 
                },
                stream = false
            };


            var json = JsonSerializer.Serialize(requestBody);
            var content = new StringContent(json, Encoding.UTF8, "application/json");

            var response = await _httpClient.PostAsync($"{_baseUrl}/v1/chat/completions", content, cancellationToken);
            response.EnsureSuccessStatusCode();

            var responseContent = await response.Content.ReadAsStringAsync();
            
            // Parse response based on the new endpoint's format
            using var doc = JsonDocument.Parse(responseContent);
            
            // Check for error first
            if (doc.RootElement.TryGetProperty("error", out var errorElement))
            {
                throw new InvalidOperationException($"Server error: {errorElement.GetString()}");
            }
            
            // Extract the assistant's message content
            // The exact path depends on the API's response format
            if (doc.RootElement.TryGetProperty("choices", out var choicesElement) && 
                choicesElement.GetArrayLength() > 0)
            {
                var firstChoice = choicesElement[0];
                if (firstChoice.TryGetProperty("message", out var messageElement) &&
                    messageElement.TryGetProperty("content", out var contentElement))
                {
                    return contentElement.GetString() ?? string.Empty;
                }
            }

            // Fallback - return the whole response
            return responseContent;
        }

        /// <summary>
        /// Stream a chat conversation with real-time events
        /// </summary>
        /// <param name="prompt">The prompt to send</param>
        /// <param name="onEvent">Callback for each SSE event received</param>
        /// <param name="cancellationToken">Cancellation token</param>
        public async Task StreamAsync(string prompt, Func<SseEvent, Task> onEvent, CancellationToken cancellationToken = default)
        {
            if (string.IsNullOrEmpty(prompt))
                throw new ArgumentException("Prompt cannot be null or empty", nameof(prompt));
            if (onEvent == null)
                throw new ArgumentNullException(nameof(onEvent));

            // Format the request body to match the expected format
            var requestBody = new
            {
                messages = new[] 
                { 
                    new { role = "user", content = prompt } 
                },
                stream = true
            };

            var json = JsonSerializer.Serialize(requestBody);
            var content = new StringContent(json, Encoding.UTF8, "application/json");

            using var request = new HttpRequestMessage(HttpMethod.Post, $"{_baseUrl}/v1/chat/completions");
            request.Content = content;
            
            using var response = await _httpClient.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken);
            response.EnsureSuccessStatusCode();

            using var stream = await response.Content.ReadAsStreamAsync();
            using var reader = new StreamReader(stream);

            string currentEvent = string.Empty;
            string currentData = string.Empty;

            while (!reader.EndOfStream && !cancellationToken.IsCancellationRequested)
            {
                var line = await reader.ReadLineAsync();
                if (line == null) break;

                if (line.StartsWith("event: "))
                {
                    currentEvent = line.Substring(7).Trim();
                }
                else if (line.StartsWith("data: "))
                {
                    currentData = line.Substring(6).Trim();
                    
                    // Emit event when we have both event type and data
                    if (!string.IsNullOrEmpty(currentEvent))
                    {
                        var sseEvent = new SseEvent
                        {
                            Event = currentEvent,
                            Data = currentData
                        };

                        await onEvent(sseEvent);

                        // Check if this is a terminal event
                        if (currentEvent == "final" || currentEvent == "error")
                        {
                            break;
                        }

                        // Reset for next event
                        currentEvent = string.Empty;
                        currentData = string.Empty;
                    }
                }
                else if (string.IsNullOrWhiteSpace(line))
                {
                    // Empty line - SSE message boundary, continue
                }
            }
        }

        /// <summary>
        /// Synchronous version of StreamAsync for IX compatibility
        /// </summary>
        /// <param name="prompt">The prompt to send</param>
        /// <param name="onEvent">Callback for each SSE event received</param>
        public void StreamWithEvents(string prompt, Action<SseEvent> onEvent)
        {
            if (onEvent == null)
                throw new ArgumentNullException(nameof(onEvent));

            var task = StreamAsync(prompt, evt =>
            {
                onEvent(evt);
                return Task.CompletedTask;
            });

            task.GetAwaiter().GetResult();
        }

        /// <summary>
        /// Test connection to the gateway
        /// </summary>
        /// <param name="cancellationToken">Cancellation token</param>
        /// <returns>True if connection successful</returns>
        public async Task<bool> TestConnectionAsync(CancellationToken cancellationToken = default)
        {
            try
            {
                var response = await _httpClient.GetAsync($"{_baseUrl}/health", cancellationToken);
                return response.IsSuccessStatusCode;
            }
            catch
            {
                return false;
            }
        }

        public void Dispose()
        {
            Dispose(true);
            GC.SuppressFinalize(this);
        }

        protected virtual void Dispose(bool disposing)
        {
            if (!_disposed && disposing)
            {
                _httpClient?.Dispose();
                _disposed = true;
            }
        }
    }
}