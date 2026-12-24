from app.task_planner import create_task_plan
from app.task_executor import execute_task_list
from app.database import create_table, add_task


def main():
    create_table()

    print("================================")
    print(" INTELLIGENT TASK AUTOMATION")
    print("================================")

    user_request = input("Enter your task: ")

    print("\nGenerating task plan...")

    plan = create_task_plan(user_request)

    if isinstance(plan, list):
        print("\nTask Plan:")
        for task in plan:
            print("-", task)

        results = execute_task_list(plan)

        for task in plan:
            add_task(str(task))

        print("\nExecution Results:")
        for result in results:
            print(result)
    else:
        print("\nClaude Response:")
        print(plan)


if __name__ == "__main__":
    main()