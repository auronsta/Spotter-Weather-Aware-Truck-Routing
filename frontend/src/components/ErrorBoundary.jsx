import { Component } from 'react'

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = { hasError: false, message: '' }
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, message: error?.message || 'Unexpected error' }
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="error-boundary" role="alert">
          <h2>Something went wrong</h2>
          <p>{this.state.message}</p>
          <button
            type="button"
            className="submit-btn"
            onClick={() => this.setState({ hasError: false, message: '' })}
          >
            Reload View
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
