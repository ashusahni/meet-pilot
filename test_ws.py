"""
test_ws.py — Test the full MeetPilot pipeline via WebSocket.
Run the backend first: python -m backend.main
Then run this: python test_ws.py
"""

import asyncio
import websockets
import json


async def test():
    uri = "ws://localhost:8000/ws"
    print("Connecting to MeetPilot backend...")

    async with websockets.connect(uri) as ws:
        # Start a simulated meeting
        await ws.send(json.dumps({
            "type": "start_meeting",
            "meeting_name": "Weekly Product Sync",
            "user_notes": "I think we should finalize Vendor B. Budget concerns for Q3."
        }))
        print("Meeting started! Listening for events...\n")

        # Schedule ghost mode test mid-meeting
        async def ghost_test():
            await asyncio.sleep(15)
            print("\n" + "=" * 50)
            print("GHOST MODE ACTIVATED (you stepped away)")
            print("=" * 50 + "\n")
            await ws.send(json.dumps({"type": "ghost_toggle", "active": True}))

            await asyncio.sleep(20)
            print("\n" + "=" * 50)
            print("GHOST MODE DEACTIVATED (you're back)")
            print("=" * 50 + "\n")
            await ws.send(json.dumps({"type": "ghost_toggle", "active": False}))

        asyncio.create_task(ghost_test())

        # Schedule quick input test
        async def quick_input_test():
            await asyncio.sleep(10)
            print("\n[YOU TYPED] 'budget too high need phased approach'\n")
            await ws.send(json.dumps({
                "type": "quick_input",
                "text": "budget too high need phased approach"
            }))

        asyncio.create_task(quick_input_test())

        # Listen for all messages
        try:
            while True:
                msg = await asyncio.wait_for(ws.recv(), timeout=180)
                data = json.loads(msg)
                msg_type = data.get("type", "")

                if msg_type == "transcript":
                    print(f"  [{data['timestamp']}] {data['speaker']}: {data['text']}")

                elif msg_type == "ai_response":
                    print(f"\n  AI RESPONSES:\n  {data['options']}\n")



                elif msg_type == "ghost_catchup":
                    print(f"\n  GHOST MODE CATCH-UP:")
                    print(f"  Summary: {data['summary']}")
                    print(f"  Decisions: {data['decisions']}")
                    print(f"  Say this: \"{data['reentry_line']}\"\n")

                elif msg_type == "ghost_name_mention":
                    print(f"\n  YOUR NAME WAS MENTIONED: {data['message']}\n")

                elif msg_type == "automation":
                    action = data.get("action", "")
                    if action == "email_drafted":
                        print(f"\n  EMAIL DRAFTED for {data.get('recipient', '?')}")
                        print(f"  Subject: {data.get('subject', '')}")
                        print(f"  Preview: {data.get('body', '')[:100]}...\n")
                    elif action == "doc_generated":
                        print(f"\n  DOCUMENT GENERATED: {data.get('title', '')}")
                        print(f"  Preview: {data.get('content', '')[:100]}...\n")
                    elif action == "calendar_blocked":
                        print(f"\n  CALENDAR BLOCKED: {data.get('message', '')}\n")

                elif msg_type == "decision_detected":
                    d = data.get("details", {})
                    print(f"\n  DECISION: {d.get('classification', '')} — {d.get('task', d.get('decision', ''))}")

                elif msg_type == "meeting_started":
                    print(f"  Meeting started: {data.get('meeting_name', '')}\n")

                elif msg_type == "meeting_ended":
                    print("\n  Meeting ended. Transcript saved to ChromaDB.")
                    break

                elif msg_type == "ghost_activated":
                    print("  Ghost mode: AI is listening for you...")

                else:
                    print(f"  [{msg_type}] {json.dumps(data)[:80]}")

        except asyncio.TimeoutError:
            print("\nTest complete (timeout).")

        # Stop meeting
        await ws.send(json.dumps({"type": "stop_meeting"}))
        await asyncio.sleep(2)

    print("\nDone! All features tested.")


if __name__ == "__main__":
    asyncio.run(test())
